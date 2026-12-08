"""Sanae gets off the GPU when something else needs it (a game, a training run, a render).

Every few seconds Windows' own GPU counters are read (\\GPU Process Memory\\Dedicated Usage and
\\GPU Engine\\Utilization Percentage, per process and adapter). They come from the Windows scheduler,
not the card, so reading them doesn't wake a sleeping NVIDIA GPU on a hybrid laptop the way
nvidia-smi / NVML polling can. Only the NVIDIA adapter counts (found once through DXGI); Sanae's
own processes (her process tree, Ollama and its llama-server runner) and the desktop compositor
are left out.

    others hold >= busy_mb of VRAM, or keep the GPU >= busy_util % busy, two checks in a row
        -> busy: her models are unloaded now, and anything local she still needs runs on the CPU
           (the language model with num_gpu 0, Whisper / Kokoro on the CPU)
    three quiet checks in a row -> free again; nothing is loaded back eagerly (on demand, as usual)

Pure parts (parse / summarise / Hysteresis) are tested; the counter reading is Windows-only.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

log = logging.getLogger(__name__)

NVIDIA = 0x10DE
# Sanae's helpers by name (Ollama runs as its own service, not under her process tree)
OWN_NAMES = {"ollama.exe", "ollama app.exe", "llama-server.exe", "ollama_llama_server.exe"}
# Always on a GPU and never "someone needing it"
IGNORE_NAMES = {"dwm.exe", "csrss.exe", "system", "idle", "explorer.exe", "searchhost.exe",
                "textinputhost.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
                "gcc.exe"}          # Gigabyte Control Center keeps a context open on the GPU
INSTANCE = re.compile(r"pid_(\d+)_luid_(0x[0-9a-f]+_0x[0-9a-f]+)", re.I)


@dataclass
class Usage:
    mb: int = 0                       # VRAM held by others on the watched adapter
    util: float = 0.0                 # the busiest other process, % of one engine
    by: str = ""                      # who: the biggest other process
    procs: dict[str, int] = field(default_factory=dict)   # name -> MB


def parse(samples: dict[str, float], luid: str) -> dict[int, float]:
    """Counter instances ('pid_123_luid_0x0_0x149D471C_phys_0[_eng_..]') -> pid -> summed value,
    for one adapter only. Engines of one process are summed per engine type by the caller's
    choice of counter; here a process's instances are added up."""
    out: dict[int, float] = {}
    luid = luid.lower()
    for name, value in samples.items():
        m = INSTANCE.search(name)
        if not m or m.group(2).lower() != luid:
            continue
        pid = int(m.group(1))
        out[pid] = out.get(pid, 0.0) + float(value or 0)
    return out


def summarise(mem: dict[int, float], util: dict[int, float], names: dict[int, str],
              own: Iterable[int]) -> Usage:
    """Per-process VRAM (bytes) and utilisation (%) -> what everyone except Sanae is using."""
    own = set(own)

    def other(pid: int) -> bool:
        name = names.get(pid, "").lower()
        return pid not in own and name not in OWN_NAMES and name not in IGNORE_NAMES

    procs = {pid: int(v // 2**20) for pid, v in mem.items() if other(pid)}
    busiest = {pid: v for pid, v in util.items() if other(pid)}
    usage = Usage(mb=sum(procs.values()), util=round(max(busiest.values(), default=0.0), 1))
    top = max(procs, key=procs.get, default=None) if procs else None
    if top is None or (busiest and procs.get(top, 0) < 200):
        top = max(busiest, key=busiest.get, default=top)
    if usage.mb or usage.util:
        usage.by = (names.get(top, "") if top is not None else "").removesuffix(".exe")
    usage.procs = {names.get(pid, str(pid)): mb for pid, mb in sorted(procs.items(), key=lambda kv: -kv[1]) if mb}
    return usage


class Hysteresis:
    """busy after `on` busy checks in a row, free after `off` quiet checks in a row."""

    def __init__(self, on: int = 2, off: int = 3):
        self.on, self.off = on, off
        self.busy = False
        self._run = 0

    def update(self, busy_now: bool) -> bool | None:
        """Returns the new state when it flips, else None."""
        if busy_now == self.busy:
            self._run = 0
            return None
        self._run += 1
        if self._run >= (self.on if busy_now else self.off):
            self.busy, self._run = busy_now, 0
            return self.busy
        return None


def nvidia_luid() -> str | None:
    """The NVIDIA adapter's LUID as the GPU counters spell it ('0x00000000_0x149d471c'), via DXGI."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class LUID(ctypes.Structure):
        _fields_ = [("Low", wintypes.DWORD), ("High", ctypes.c_long)]

    class DESC1(ctypes.Structure):
        _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", ctypes.c_uint),
                    ("DeviceId", ctypes.c_uint), ("SubSysId", ctypes.c_uint), ("Revision", ctypes.c_uint),
                    ("DedicatedVideoMemory", ctypes.c_size_t), ("DedicatedSystemMemory", ctypes.c_size_t),
                    ("SharedSystemMemory", ctypes.c_size_t), ("AdapterLuid", LUID), ("Flags", ctypes.c_uint)]

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    def call(obj, index, restype, *args):
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *[type(a) for a in args])(vtbl[index])
        return fn(obj, *args)

    def ptr(x):
        return ctypes.c_void_p(ctypes.addressof(x))

    try:
        iid = GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
        factory = ctypes.c_void_p()
        if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0:
            return None
        try:
            for i in range(8):
                adapter = ctypes.c_void_p()
                if call(factory, 12, ctypes.c_long, ctypes.c_uint(i), ptr(adapter)) != 0:   # EnumAdapters1
                    break
                desc = DESC1()
                call(adapter, 10, ctypes.c_long, ptr(desc))                                # GetDesc1
                call(adapter, 2, ctypes.c_ulong)                                                    # Release
                if desc.VendorId == NVIDIA:
                    return f"0x{desc.AdapterLuid.High & 0xFFFFFFFF:08x}_0x{desc.AdapterLuid.Low:08x}"
        finally:
            call(factory, 2, ctypes.c_ulong)
    except (OSError, AttributeError, ValueError) as e:
        log.debug("DXGI adapter lookup failed: %s", e)
    return None


class Counters:
    """Windows PDH query for the two GPU counters (pywin32)."""

    def __init__(self):
        import win32pdh

        self.pdh = win32pdh
        self.q = win32pdh.OpenQuery()
        self.mem = win32pdh.AddEnglishCounter(self.q, r"\GPU Process Memory(*)\Dedicated Usage")
        self.eng = win32pdh.AddEnglishCounter(self.q, r"\GPU Engine(*)\Utilization Percentage")
        win32pdh.CollectQueryData(self.q)          # rates need two samples

    def read(self) -> tuple[dict[str, float], dict[str, float]]:
        p = self.pdh
        p.CollectQueryData(self.q)
        try:
            mem = p.GetFormattedCounterArray(self.mem, p.PDH_FMT_LARGE)
        except p.error:
            mem = {}
        try:
            eng = p.GetFormattedCounterArray(self.eng, p.PDH_FMT_DOUBLE | p.PDH_FMT_NOCAP100)
        except p.error:
            eng = {}
        return mem, eng


def own_pids() -> set[int]:
    """Sanae's process and everything under it (the avatar, the app window, their WebView2s)."""
    import psutil

    me = psutil.Process()
    pids = {me.pid}
    try:
        pids |= {c.pid for c in me.children(recursive=True)}
        parent = me.parent()                       # the venv's launcher stub
        if parent is not None and (parent.name() or "").lower().startswith("python"):
            pids.add(parent.pid)
            pids |= {c.pid for c in parent.children(recursive=True)}
    except psutil.Error:
        pass
    return pids


class GpuGuard:
    def __init__(self, on_busy: Callable[[Usage], None] | None = None,
                 on_free: Callable[[Usage], None] | None = None,
                 busy_mb: int = 1500, busy_util: float = 35.0, every_s: float = 5.0):
        self.on_busy, self.on_free = on_busy, on_free
        self.busy_mb, self.busy_util, self.every_s = busy_mb, busy_util, every_s
        self.state = Hysteresis()
        self.last = Usage()
        self.luid: str | None = None
        self._stop = threading.Event()

    @property
    def busy(self) -> bool:
        return self.state.busy

    def check(self, usage: Usage) -> bool | None:
        """One reading -> the new state if it flipped (callbacks run), else None."""
        self.last = usage
        flipped = self.state.update(usage.mb >= self.busy_mb or usage.util >= self.busy_util)
        if flipped is True:
            log.info("GPU busy (%s: %d MB, %.0f%%): Sanae keeps off it", usage.by or "another app", usage.mb, usage.util)
            if self.on_busy:
                self.on_busy(usage)
        elif flipped is False:
            log.info("GPU free again (others %d MB, %.0f%%)", usage.mb, usage.util)
            if self.on_free:
                self.on_free(usage)
        return flipped

    def read(self, counters: Counters) -> Usage:
        import psutil

        mem_raw, eng_raw = counters.read()
        mem, util = parse(mem_raw, self.luid), parse(eng_raw, self.luid)
        names: dict[int, str] = {}
        for pid in set(mem) | set(util):
            try:
                names[pid] = psutil.Process(pid).name()
            except psutil.Error:
                names[pid] = ""
        return summarise(mem, util, names, own_pids())

    def start(self) -> "GpuGuard | None":
        self.luid = nvidia_luid()
        if not self.luid:
            log.info("GPU guard off: no NVIDIA adapter found")
            return None
        try:
            counters = Counters()
        except Exception as e:                                # pywin32 missing, counters disabled
            log.warning("GPU guard off: can't read the GPU counters (%s)", e)
            return None

        def loop():
            while not self._stop.wait(self.every_s):
                try:
                    self.check(self.read(counters))
                except Exception:
                    log.exception("GPU guard check failed")
                    time.sleep(30)

        threading.Thread(target=loop, name="gpu-guard", daemon=True).start()
        log.info("GPU guard on (adapter %s): yields at %d MB or %.0f%% used by other apps",
                 self.luid, self.busy_mb, self.busy_util)
        return self

    def stop(self):
        self._stop.set()
