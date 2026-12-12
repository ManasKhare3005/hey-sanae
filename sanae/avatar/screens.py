"""Her own screen: a small display (like the 7" touch screen next to the laptop) where she lives
full-screen instead of floating in the corner.

`avatar.screen` in config.yaml:
- "auto": a non-primary display that is small: EDID width under SMALL_CM, or at most SMALL_PX
  pixels (cheap panels report odd sizes: the 7" one says 24 cm)
- "off": always the corner window
- an EDID code such as "GRA544B" (the maker + product code Windows shows in the monitor's
  hardware id): that display, whatever its size

Monitor sizes come from each display's EDID in the registry (bytes 21-22 = image size in cm), so
no WMI call is needed. choose() is pure and tested; monitors() reads Windows.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)
SMALL_CM = 25          # ~11" across; laptop panels are ~34 cm, desk monitors 50+
SMALL_PX = (1280, 800)


@dataclass(frozen=True)
class Monitor:
    device: str                         # \\.\DISPLAY2
    rect: tuple[int, int, int, int]     # left, top, right, bottom (physical pixels)
    primary: bool
    code: str = ""                      # EDID maker + product, e.g. GRA544B
    width_cm: int = 0                   # 0 = unknown

    @property
    def size(self) -> tuple[int, int]:
        return self.rect[2] - self.rect[0], self.rect[3] - self.rect[1]


def choose(monitors: list[Monitor], setting) -> Monitor | None:
    """The display she should live on, or None for the usual corner window."""
    setting = str(setting or "off").strip()
    if setting.lower() in ("off", "false", "no", "none", ""):
        return None
    if setting.lower() != "auto":
        return next((m for m in monitors if m.code.lower() == setting.lower()), None)
    def is_small(m: Monitor) -> bool:
        w, h = m.size
        return 0 < m.width_cm < SMALL_CM or (w <= SMALL_PX[0] and h <= SMALL_PX[1])

    small = [m for m in monitors if not m.primary and is_small(m)]
    return min(small, key=lambda m: m.size[0] * m.size[1]) if small else None


def _edid_width_cm(code: str, instance: str) -> int:
    """Image width in cm from the display's EDID (HKLM\\...\\Enum\\DISPLAY\\<code>\\<instance>)."""
    try:
        import winreg

        key = rf"SYSTEM\CurrentControlSet\Enum\DISPLAY\{code}\{instance}\Device Parameters"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            edid, _ = winreg.QueryValueEx(k, "EDID")
        return int(edid[21]) if len(edid) > 22 else 0
    except OSError:
        return 0


def monitors() -> list[Monitor]:
    """The displays that are on now (physical pixel rects, so call from a DPI-aware process)."""
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32

    class MONITORINFOEX(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    class DISPLAY_DEVICE(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32), ("DeviceString", wintypes.WCHAR * 128),
                    ("StateFlags", wintypes.DWORD), ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]

    found: list[Monitor] = []

    def one(hmon, _dc, _rect, _param):
        info = MONITORINFOEX()
        info.cbSize = ctypes.sizeof(info)
        if not u.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return 1
        r = info.rcMonitor
        code, width = "", 0
        dd = DISPLAY_DEVICE()
        dd.cb = ctypes.sizeof(dd)
        # flag 1 = EDD_GET_DEVICE_INTERFACE_NAME: \\?\DISPLAY#GRA544B#5&3341a8a8&0&UID261#{...}
        if u.EnumDisplayDevicesW(info.szDevice, 0, ctypes.byref(dd), 1):
            parts = dd.DeviceID.split("#")
            if len(parts) >= 3:
                code = parts[1]
                width = _edid_width_cm(code, parts[2])
        found.append(Monitor(info.szDevice, (r.left, r.top, r.right, r.bottom), bool(info.dwFlags & 1), code, width))
        return 1

    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    u.EnumDisplayMonitors(None, None, proc(one), 0)
    return found


def side(m: Monitor) -> str:
    """Which side of the laptop screen hers is on ("left" / "right"); the primary display starts at x 0."""
    return "left" if m.rect[0] + m.rect[2] < 0 else "right"


def stage_screen(setting) -> Monitor | None:
    try:
        return choose(monitors(), setting)
    except Exception as exc:
        log.debug("screens: %s", exc)
        return None
