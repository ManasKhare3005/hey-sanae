"""Sanae on another laptop: a window onto the laptop that runs her (nothing heavy runs here).

    python -m sanae.client                     find the Sanae laptop on Tailscale (machine name "max")
    python -m sanae.client --url https://max.<tailnet>.ts.net
    python -m sanae.client --host <machine>    another machine name

The first time, the page asks for access and shows a code; approve it on the main laptop
(Privacy tab -> Devices) with your face. The key lives in this window's own browser storage
(data/client-webview, a cookie only Sanae's pages can use). Ctrl+Alt+Y (config hotkey.combo):
tap to talk through this laptop's mic, tap again to send; her reply plays here.
Needs only pywebview (and Tailscale): no models, no GPU.
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger(__name__)


def find_url(host: str = "max") -> str | None:
    """https://<host>.<tailnet>.ts.net from `tailscale status`: the peer whose machine name is `host`."""
    exe = shutil.which("tailscale") or next((p for p in (r"C:\Program Files\Tailscale\tailscale.exe",)
                                             if Path(p).exists()), None)
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=6,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return pick_peer(json.loads(out), host)
    except Exception as exc:
        log.warning("tailscale status failed: %s", exc)
        return None


def pick_peer(status: dict, host: str) -> str | None:
    want = host.lower()
    for peer in (status.get("Peer") or {}).values():
        dns = (peer.get("DNSName") or "").rstrip(".")
        if (peer.get("HostName") or "").lower() == want or dns.lower().split(".")[0] == want:
            return f"https://{dns}" if dns else None
    return None


def main(argv: list[str] | None = None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", help="the Sanae laptop's address, e.g. https://max.tail1234.ts.net")
    p.add_argument("--host", default="max", help="its Tailscale machine name (default: max)")
    p.add_argument("--hotkey", default="ctrl+alt+y")
    args = p.parse_args(argv)
    url = (args.url or find_url(args.host) or "").rstrip("/")
    if not url:
        raise SystemExit(f"Couldn't find '{args.host}' on Tailscale. Is Tailscale on? Or pass --url https://...")

    import webview

    window = webview.create_window("Sanae", url=url + "/", width=1360, height=860, min_size=(420, 560),
                                   background_color="#160f16", text_select=True)
    try:
        from .hotkey import Hotkey

        def talk():
            try:
                window.evaluate_js("window.sanaeTalk && window.sanaeTalk()")
            except Exception:
                pass

        Hotkey(args.hotkey, talk, lambda: None).start()
    except Exception as exc:
        log.warning("no hotkey: %s", exc)
    webview.start(private_mode=False, storage_path=str(ROOT / "data" / "client-webview"))


if __name__ == "__main__":
    main()
