"""System tray icon for background mode (started by install_autostart.ps1 at login).

Menu: open the Sanae window (or the dashboard in a browser), pause/resume listening, put the models to sleep (free the GPU,
e.g. before gaming) and wake them again, quit. The voice loop reads `paused` and `quit` between audio frames.
"""
from __future__ import annotations

from pathlib import Path

import logging
import webbrowser
from typing import Callable

log = logging.getLogger(__name__)


FACE = Path(__file__).parent / "app" / "sanae-face.png"     # her face in a glowing ring (the app icon)


def _icon_image(paused: bool = False):
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    if FACE.exists():
        img = Image.open(FACE).convert("RGBA").resize((64, 64), Image.LANCZOS)
        if paused:                                              # greyed out while the mic is paused
            alpha = img.getchannel("A")
            img = ImageEnhance.Brightness(img.convert("L").convert("RGBA")).enhance(0.75)
            img.putalpha(alpha)
        return img
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    core = (100, 116, 139) if paused else (34, 211, 238)
    ImageDraw.Draw(glow).ellipse((6, 6, 58, 58), fill=core + (140,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(4)))
    d = ImageDraw.Draw(img)
    d.ellipse((14, 14, 50, 50), fill=core + (255,))
    d.ellipse((20, 18, 32, 30), fill=(230, 252, 255, 220))
    return img


class Tray:
    def __init__(self, name: str, dashboard_url: str, free_gpu: Callable[[], None], controls=None,
                 toggle_avatar: Callable[[], None] | None = None, reset_avatar: Callable[[], None] | None = None,
                 wake: Callable[[], None] | None = None, asleep: Callable[[], bool] | None = None):
        from .events import Controls

        self.name = name
        self.url = dashboard_url
        self.free_gpu = free_gpu
        self.wake = wake                            # models back (the menu item flips while they sleep)
        self.asleep = asleep or (lambda: False)
        self.toggle_avatar = toggle_avatar
        self.reset_avatar = reset_avatar
        self.controls = controls or Controls()
        self.paused = self.controls.paused          # shared with the overlay and the API
        self.quit = self.controls.quit
        self.icon = None

    def start(self):
        try:
            import pystray
        except ImportError:
            log.warning("pystray not installed; running without a tray icon")
            return self
        item = pystray.MenuItem
        menu = pystray.Menu(
            item(f"Open {self.name}", self._open, default=True),
            item("Open in browser", lambda: webbrowser.open(self.url)),
            item(lambda _: "Resume listening" if self.paused.is_set() else "Pause listening", self._toggle),
            item(lambda _: "Wake her up (load models)" if self.wake and self.asleep() else "Sleep models (free GPU)",
                 self._sleep_or_wake),
            *([item("Show / hide avatar", lambda: self._safe(self.toggle_avatar))] if self.toggle_avatar else []),
            *([item("Reset avatar position", lambda: self._safe(self.reset_avatar))] if self.reset_avatar else []),
            pystray.Menu.SEPARATOR,
            item(f"Quit {self.name}", self._quit),
        )
        self.icon = pystray.Icon("sanae", _icon_image(), f"{self.name}: listening", menu)
        self.icon.run_detached()
        return self

    def _sleep_or_wake(self):
        self._safe(self.wake if self.wake and self.asleep() else self.free_gpu)
        if self.icon is not None:
            self.icon.update_menu()

    def _open(self):
        """Sanae's own window (falls back to the browser if pywebview isn't installed)."""
        try:
            import webview  # noqa: F401

            from .app import open_app

            open_app()
        except Exception:
            webbrowser.open(self.url)

    def set_status(self, text: str):
        if self.icon is not None:
            self.icon.title = f"{self.name}: {text}"[:120]

    def _toggle(self):
        if self.paused.is_set():
            self.paused.clear()
        else:
            self.paused.set()
        if self.icon is not None:
            self.icon.icon = _icon_image(self.paused.is_set())
            self.set_status("paused" if self.paused.is_set() else "listening")
            self.icon.update_menu()

    def _quit(self):
        self.quit.set()
        if self.icon is not None:
            self.icon.stop()

    @staticmethod
    def _safe(fn):
        try:
            fn()
        except Exception as exc:
            log.warning("tray action failed: %s", exc)
