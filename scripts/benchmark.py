"""Measure the local pipeline and write docs/benchmarks.json (the numbers in the README).

    .\\.venv\\Scripts\\python scripts\\benchmark.py            (all, about 15 minutes)
    .\\.venv\\Scripts\\python scripts\\benchmark.py --no-evals (skip the command accuracy run)
    .\\.venv\\Scripts\\python scripts\\benchmark.py --claude   (only the accuracy run, through Claude Code, your plan)

Ollama must be running and Sanae must not be. Everything is local: Claude is forced off, tools are
stubbed, storage is a temp folder, and no mic, speaker or screen is touched. All speech is synthetic
(Piper voices), so the wake word and transcription results are a clean-room baseline, not a promise
about your room and your accent.
"""
from __future__ import annotations

import json
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

os.environ["SANAE_LAB"] = "1"                 # the real database is refused from here on
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import psutil  # noqa: E402
import requests  # noqa: E402
from scipy.signal import resample_poly  # noqa: E402

from sanae.config import load_config, resolve_path  # noqa: E402
from sanae.evals import build_for_eval, run as run_evals  # noqa: E402
from sanae.stt import SpeechToText  # noqa: E402
from sanae.tone import ToneModel  # noqa: E402
from sanae.tts import PiperTTS, make_voice  # noqa: E402
from sanae.turn import TurnDetector  # noqa: E402
from sanae.wakeword import make_detector  # noqa: E402

OUT = ROOT / "docs" / "benchmarks.json"
RATE = 16000
FRAME = 1280
VOICES = ["en_US-hfc_female", "en_US-hfc_male", "en_US-amy", "en_US-kristin", "en_US-ryan", "en_GB-jenny_dioco"]
SENTENCES = [
    "What's on my calendar tomorrow morning?",
    "Remind me to call the dentist on Friday at ten.",
    "Open Spotify and play something quiet.",
    "How long until my networks assignment is due?",
    "Set the volume to thirty percent.",
    "I had a really long day and I just want to talk for a bit.",
    "Search the web for the most recent Super Bowl winner.",
    "Add milk, eggs and bread to my shopping list.",
    "Can you explain how a three way handshake works?",
    "Take notes on this lecture until I tell you to stop.",
    "What did the professor say about the midterm?",
    "Turn off the lights in ten minutes and lock the laptop.",
]
NOT_WAKE = SENTENCES + [
    "Hey Sarah, are you coming over tonight?",
    "Hey, say it again please.",
    "Sunny days are coming this week.",
    "Hey Siri, what's the weather like?",
    "Okay Google, set a timer.",
    "My neighbor Sanjay fixed the fence.",
    "Hay is stacked in the barn behind the house.",
    "The sonata was lovely, she said.",
]
CHAT = [
    "How's your evening going?",
    "What's a good snack while studying?",
    "Tell me something interesting about octopuses.",
    "I finally finished my assignment.",
    "What should I name a pet turtle?",
    "Do you think I should go for a walk?",
    "What time is it?",
    "Remind me to stretch at 9 pm.",
    "Add laundry to my list.",
    "Why is the sky blue?",
]


def to_16k(audio: np.ndarray, sr: int) -> np.ndarray:
    audio = audio.astype(np.float32)
    if audio.size and np.abs(audio).max() > 2:
        audio = audio / 32768.0
    return resample_poly(audio, RATE, sr).astype(np.float32) if sr != RATE else audio


def stats(values: list[float], digits: int = 1) -> dict:
    values = sorted(values)
    p95 = values[min(len(values) - 1, round(0.95 * (len(values) - 1)))]
    return {"n": len(values), "median": round(statistics.median(values), digits), "p95": round(p95, digits),
            "min": round(values[0], digits), "max": round(values[-1], digits)}


def words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("-", " ")).split()


def distance(a: list[str], b: list[str]) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def machine() -> dict:
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                         capture_output=True, text=True).stdout.strip()
    cpu = subprocess.run(["powershell", "-NoProfile", "-c", "(Get-CimInstance Win32_Processor).Name"],
                         capture_output=True, text=True).stdout.strip() or platform.processor()
    return {"cpu": cpu, "logical_cores": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30),
            "gpu": gpu, "os": platform.system() + " " + platform.release(), "python": platform.python_version(),
            "date": time.strftime("%Y-%m-%d")}


def vram_used() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[0])


def bench_voice(cfg) -> tuple[dict, list]:
    voice = make_voice(cfg.tts)
    ms, ratio, clips = [], [], []
    for _ in range(2):                              # the first pass warms it up; only the second counts
        ms, ratio, clips = [], [], []
        for text in SENTENCES:
            t0 = time.perf_counter()
            audio, sr = voice.synthesize(text)
            took = time.perf_counter() - t0
            ms.append(took * 1000)
            ratio.append(took / (len(audio) / sr))
            clips.append((text, to_16k(audio, sr)))
    return {"engine": "Piper en_US-hfc_female medium, CPU", "sentence_ms": stats(ms, 0), "realtime_factor": stats(ratio, 3)}, clips


def bench_stt(cfg, clips) -> tuple[dict, object]:
    t0 = time.perf_counter()
    stt = SpeechToText(cfg.stt.model, cfg.stt.device, cfg.stt.compute_type, prompt=cfg.stt.get("prompt"), cpu_threads=cfg.stt.get("cpu_threads", 0))
    load = time.perf_counter() - t0
    stt.whisper(clips[0][1])
    secs, ratio, errors, total = [], [], 0, 0
    for text, audio in clips:
        t0 = time.perf_counter()
        heard = stt.whisper(audio)
        took = time.perf_counter() - t0
        secs.append(took)
        ratio.append(took / (len(audio) / RATE))
        errors += distance(words(text), words(heard))
        total += len(words(text))
    return {"engine": f"faster-whisper {cfg.stt.model} {cfg.stt.compute_type}, CPU, {cfg.stt.get('cpu_threads', 0)} threads",
            "load_s": round(load, 1), "seconds": stats(secs, 2), "realtime_factor": stats(ratio, 2),
            "word_error_rate": round(errors / total, 3), "words": total}, stt


def run_detector(det, audio: np.ndarray) -> tuple[int, list[float]]:
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    hits, times = 0, []
    for i in range(0, len(pcm) - FRAME, FRAME):
        t0 = time.perf_counter()
        hits += bool(det.process(pcm[i:i + FRAME]))
        times.append((time.perf_counter() - t0) * 1000)
    return hits, times


def bench_wake(cfg) -> dict:
    det = make_detector(cfg.wake_word)
    rng = np.random.default_rng(7)
    spell = cfg.tts.get("spellings")
    pad = lambda n: np.zeros(int(n * RATE), dtype=np.float32)  # noqa: E731
    clean_hits = noisy_hits = calls = 0
    frame_ms: list[float] = []
    false_hits, false_seconds = 0, 0.0
    voices = []
    for name in VOICES:
        if not (resolve_path("models/piper") / f"{name}-medium.onnx").exists():
            continue
        voices.append(name)
        for speed in (0.9, 1.0, 1.1):
            tts = PiperTTS(f"models/piper/{name}-medium.onnx", speed, spell)
            call = to_16k(*tts.synthesize("Hey Sanae"))
            call = call / max(np.abs(call).max(), 1e-6) * 0.5
            for lead in (0.8, 0.86, 0.93, 1.0):       # the frame boundary falls somewhere else each time
                clip = np.concatenate([pad(lead), call, pad(1.5)])
                calls += 1
                det.reset()
                det._last_fire = 0.0                   # no cooldown between test clips
                hits, t = run_detector(det, clip)
                clean_hits += hits > 0
                frame_ms += t
                det.reset()
                det._last_fire = 0.0
                noise = rng.normal(0, 1, clip.size).astype(np.float32)
                noise *= np.sqrt(np.mean(call ** 2)) / 10 ** (15 / 20)    # 15 dB below the speech
                hits, _ = run_detector(det, clip + noise)
                noisy_hits += hits > 0
        tts = PiperTTS(f"models/piper/{name}-medium.onnx", 1.0, spell)
        for text in NOT_WAKE:
            clip = np.concatenate([pad(0.3), to_16k(*tts.synthesize(text)), pad(0.5)])
            det.reset()
            det._last_fire = 0.0
            hits, _ = run_detector(det, clip)
            false_hits += hits
            false_seconds += len(clip) / RATE
    return {"engine": "sherpa-onnx open-vocabulary keyword spotter, 4 staggered streams, CPU", "voices": len(voices),
            "calls": calls, "detected_clean": round(clean_hits / calls, 3), "detected_noise_15db": round(noisy_hits / calls, 3),
            "false_triggers": false_hits, "negative_minutes": round(false_seconds / 60, 1),
            "negative_phrases": len(NOT_WAKE), "frame_ms": stats(frame_ms, 2), "frame_length_ms": 80}


def bench_small_models(cfg, clips) -> dict:
    out = {}
    tone = ToneModel(cfg.hearing.get("tone_model", "models/tone/ser.mm8.onnx"))
    audio = clips[5][1]
    tone.score(audio)
    times = []
    for _ in range(20):
        t0 = time.perf_counter()
        tone.score(audio)
        times.append((time.perf_counter() - t0) * 1000)
    out["tone_ms"] = stats(times, 0)
    turn = TurnDetector(cfg.hearing.get("turn_model", "models/turn"))
    turn.p_done("so I was thinking that maybe")
    times = []
    for _ in range(50):
        t0 = time.perf_counter()
        turn.p_done("so I was thinking that maybe we could")
        times.append((time.perf_counter() - t0) * 1000)
    out["turn_ms"] = stats(times, 0)
    from sanae.memory import FastEmbedder

    embed = FastEmbedder()
    embed.embed(["warm up"])
    times = []
    for text, _ in clips * 3:
        t0 = time.perf_counter()
        embed.embed([text])
        times.append((time.perf_counter() - t0) * 1000)
    out["embedding_ms"] = stats(times, 0)
    return out


def bench_llm(cfg) -> dict:
    """Real load time and VRAM, then a real-sized request: her system prompt + tool schemas."""
    host, model = cfg.llm.host, cfg.llm.fast_model
    requests.post(f"{host}/api/generate", json={"model": model, "keep_alive": 0}, timeout=60)
    time.sleep(3)
    before = vram_used()
    options = {"num_ctx": cfg.llm.get("num_ctx", 4096), "num_gpu": cfg.llm.get("fast_model_gpu_layers", 99)}
    t0 = time.perf_counter()
    requests.post(f"{host}/api/generate", json={"model": model, "keep_alive": "15m", "options": options}, timeout=300)
    load = time.perf_counter() - t0
    time.sleep(1)
    after = vram_used()
    size = next((m for m in requests.get(f"{host}/api/ps", timeout=10).json()["models"] if m["name"] == model), {})
    return {"model": model, "load_s": round(load, 1), "vram_before_mb": before, "vram_after_mb": after,
            "model_vram_mb": round(size.get("size_vram", 0) / 2**20),
            "on_gpu": round(size.get("size_vram", 0) / max(size.get("size", 1), 1), 3)}


def bench_voice_to_voice(cfg, stt) -> dict:
    """Time from the end of your sentence to her first sentence ready to play, on the warm path.

    Real agent, persona, tool selection and memory; tools stubbed; Whisper on a synthesized recording."""
    agent, _calls, _tokens = build_for_eval(cfg)
    voice = make_voice(cfg.tts)
    raw = []
    real_chat = agent.llm.chat

    def chat(*a, **kw):
        reply = real_chat(*a, **kw)
        if reply.raw:
            raw.append(reply.raw)
        return reply
    agent.llm.chat = chat
    agent.handle("hello")
    raw.clear()
    stt_s, think_s, tts_s, total_s, full_s = [], [], [], [], []
    for _ in range(2):
        for text in CHAT:
            audio = to_16k(*voice.synthesize(text))
            agent.history.clear()
            t0 = time.perf_counter()
            heard = stt.whisper(audio)
            t1 = time.perf_counter()
            first: dict = {}
            buf: list[str] = []

            def on_text(piece, buf=buf, first=first):
                if piece and "t" not in first:
                    buf.append(piece)
                    joined = "".join(buf)
                    if re.search(r"[.!?](\s|$)", joined):
                        first["t"], first["text"] = time.perf_counter(), re.sub(r"\[[a-z_]+\]", "", joined).strip()
            answer = agent.handle(heard, on_text=on_text)
            t2 = time.perf_counter()
            ready = first.get("t", t2)
            sentence = first.get("text") or answer or "Okay."
            t3 = time.perf_counter()
            voice.synthesize(sentence)
            synth = time.perf_counter() - t3
            stt_s.append(t1 - t0)
            think_s.append(ready - t1)
            tts_s.append(synth)
            total_s.append(t1 - t0 + ready - t1 + synth)
            full_s.append(t2 - t1)
    prompt = [r["prompt_eval_count"] / (r["prompt_eval_duration"] / 1e9) for r in raw
              if r.get("prompt_eval_count", 0) >= 300 and r.get("prompt_eval_duration")]
    write = [r["eval_count"] / (r["eval_duration"] / 1e9) for r in raw
             if r.get("eval_count", 0) >= 5 and r.get("eval_duration")]
    return {"requests": len(total_s), "whisper_s": stats(stt_s, 2), "model_to_first_sentence_s": stats(think_s, 2),
            "voice_s": stats(tts_s, 2), "total_to_first_audio_s": stats(total_s, 2), "full_reply_s": stats(full_s, 2),
            "prompt_tok_s": stats(prompt, 0) if prompt else None, "write_tok_s": stats(write, 0) if write else None}


def claude_commands():
    """The same commands through brain.chat (Claude Code, your plan). Tools still stubbed."""
    cfg = load_config()
    cfg["brain"] = {**dict(cfg.brain), "cloud": True, "chat": True}
    cfg["secrets"] = {}
    cfg["projects"] = {"folders": []}
    s = run_evals(cfg=cfg, verbose=False)["summary"]
    results = json.loads(OUT.read_text(encoding="utf-8"))
    results["commands_claude"] = {k: s[k] for k in ("n", "tool_accuracy", "full_accuracy", "p50_s", "p95_s", "categories") if k in s}
    OUT.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print("claude", results["commands_claude"], flush=True)


def main():
    if "--claude" in sys.argv:
        return claude_commands()
    cfg = load_config()
    # Local models only, no real accounts, nothing outside a temp folder
    cfg["brain"] = {"cloud": False, "chat": False}
    cfg["secrets"] = {}
    cfg["projects"] = {"folders": []}
    results: dict = {"machine": machine()}
    try:
        requests.get(f"{cfg.llm.host}/api/tags", timeout=5).raise_for_status()
    except Exception:
        sys.exit("Ollama isn't running.")
    voice, clips = bench_voice(cfg)
    results["voice"] = voice
    print("voice", voice, flush=True)
    results["stt"], stt = bench_stt(cfg, clips)
    print("stt", results["stt"], flush=True)
    results["small_models"] = bench_small_models(cfg, clips)
    print("small", results["small_models"], flush=True)
    results["wake"] = bench_wake(cfg)
    print("wake", results["wake"], flush=True)
    results["llm"] = bench_llm(cfg)
    print("llm", results["llm"], flush=True)
    results["voice_to_voice"] = bench_voice_to_voice(cfg, stt)
    print("v2v", results["voice_to_voice"], flush=True)
    if "--no-evals" not in sys.argv:
        cfg = load_config()
        cfg["brain"] = {"cloud": False, "chat": False}
        cfg["secrets"] = {}
        cfg["projects"] = {"folders": []}
        s = run_evals(cfg=cfg, verbose=False)["summary"]
        results["commands"] = {k: s[k] for k in ("n", "tool_accuracy", "full_accuracy", "p50_s", "p95_s", "categories") if k in s}
        print("evals", results["commands"], flush=True)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print("saved", OUT)


if __name__ == "__main__":
    main()
