"""GPU guard: who else is using the NVIDIA GPU, and Sanae getting off it."""
from sanae.gpuguard import GpuGuard, Hysteresis, Usage, parse, summarise

NV = "0x00000000_0x149D471C"
IGPU = "0x00000000_0x0001318C"


def test_parse_keeps_one_adapter_and_adds_up_a_process():
    samples = {
        f"pid_10_luid_{NV}_phys_0_eng_0_engtype_3D": 40.0,
        f"pid_10_luid_{NV}_phys_0_eng_1_engtype_Compute_0": 30.0,
        f"pid_11_luid_{IGPU}_phys_0_eng_0_engtype_3D": 90.0,          # the iGPU: not ours to watch
        "garbage": 5.0,
    }
    assert parse(samples, NV.lower()) == {10: 70.0}


def test_summarise_leaves_out_sanae_ollama_and_the_desktop():
    mem = {1: 3000 * 2**20, 2: 2900 * 2**20, 3: 300 * 2**20, 4: 1800 * 2**20}
    util = {1: 5.0, 2: 90.0, 3: 10.0, 4: 60.0}
    names = {1: "pythonw.exe", 2: "llama-server.exe", 3: "dwm.exe", 4: "VALORANT-Win64-Shipping.exe"}
    u = summarise(mem, util, names, own=[1])
    assert u.mb == 1800 and u.util == 60.0 and u.by == "VALORANT-Win64-Shipping"


def test_nobody_named_when_nothing_is_used():
    u = summarise({}, {7: 0.0}, {7: "RuntimeBroker.exe"}, own=[])
    assert u.mb == 0 and u.by == ""


def test_hysteresis_needs_two_busy_and_three_quiet_checks():
    h = Hysteresis(on=2, off=3)
    assert h.update(True) is None and h.update(True) is True
    assert h.update(False) is None and h.update(True) is None       # a blip resets the quiet run
    assert [h.update(False) for _ in range(3)] == [None, None, False]


def test_guard_calls_back_once_per_flip():
    calls = []
    g = GpuGuard(on_busy=lambda u: calls.append(("busy", u.by)), on_free=lambda u: calls.append("free"),
                 busy_mb=1500, busy_util=35)
    training = Usage(mb=5200, util=97.0, by="python")
    for u in [training] * 4 + [Usage()] * 3:
        g.check(u)
    assert calls == [("busy", "python"), "free"]
    g.check(Usage(mb=200, util=50.0, by="blender"))                 # busy by utilisation alone
    g.check(Usage(mb=200, util=50.0, by="blender"))
    assert calls[-1] == ("busy", "blender") and g.busy


def test_llm_runs_on_the_cpu_and_preloads_nothing_while_yielding(monkeypatch):
    from sanae.llm import OllamaClient

    sent = []
    monkeypatch.setattr("sanae.llm.requests.post", lambda url, json, timeout, **kw: sent.append(json))
    client = OllamaClient("http://x", num_ctx=8192, gpu_layers={"fast": 99}, tight_num_ctx=2048)
    busy = {"on": True}
    client.yield_gpu = lambda: busy["on"]
    assert client._options("fast") == {"temperature": 0.3, "num_gpu": 0, "num_ctx": 2048}
    client.preload("fast")
    assert sent == []
    busy["on"] = False
    assert client._options("fast")["num_gpu"] == 99
