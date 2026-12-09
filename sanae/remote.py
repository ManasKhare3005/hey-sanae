"""Phone access (Phase 4): the pairing token, who counts as "local", audio in/out, pairing QR.

The API stays bound to 127.0.0.1. The phone reaches it through `tailscale serve`, which
proxies https://<laptop>.<tailnet>.ts.net to 127.0.0.1:8765 and adds forwarding headers.
So a request is local only if it comes from loopback *without* those headers; everything
else must present the token (Authorization: Bearer <token>, or ?token= for WebSockets).

Loopback alone isn't enough: every web page you open runs in a browser on this laptop. A page
on evil.example can POST to http://127.0.0.1:8765 (a text/plain body is still parsed as JSON),
open the event WebSocket (WebSockets ignore CORS), or rebind its own hostname to 127.0.0.1 and
read /api/pair (the phone token). So "local" also needs the Host header to be a loopback name
(rebinding keeps the attacker's hostname) and any Origin to be a loopback origin (the dashboard,
the desktop app and the avatar page are all served from 127.0.0.1), and the browser must not
mark it cross-site (Sec-Fetch-Site, for requests without an Origin such as <img>).
"""
from __future__ import annotations

import hmac
import io
import json
import logging
import secrets
import shutil
import subprocess
import wave
from pathlib import Path
from urllib.parse import quote, urlsplit

import numpy as np

from .config import ROOT

log = logging.getLogger(__name__)
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
PROXY_HEADERS = ("x-forwarded-for", "tailscale-user-login", "x-forwarded-host", "forwarded")


def load_token(path: str | Path = "data/phone_token.txt") -> str:
    """The phone's access token: created once. Kept in Windows Credential Manager (credstore.py);
    elsewhere (tests, other systems) in data/ (git-ignored)."""
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    from . import credstore

    if credstore.available():
        return credstore.phone_token(p, credstore.WindowsStore(), lambda: secrets.token_urlsafe(32))
    if p.exists():
        token = p.read_text(encoding="utf-8").strip()
        if len(token) >= 24:
            return token
    p.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    p.write_text(token, encoding="utf-8")
    return token


def rotate_token(path: str | Path = "data/phone_token.txt") -> str:
    """A new phone token (the phone has to pair again): 'Remove' on the Phone device."""
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    token = secrets.token_urlsafe(32)
    from . import credstore

    if credstore.available():
        credstore.WindowsStore().put(credstore.TOKEN_NAME, token)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(token, encoding="utf-8")
    return token


def bearer(headers) -> str:
    auth = headers.get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


def same_site(headers) -> bool:
    """For a cookie-signed request: the page that sent it is Sanae's own (its Origin is this host).
    Cookies ride along on requests other sites trigger; a Bearer header never does."""
    origin = headers.get("origin")
    if origin is None:
        return headers.get("sec-fetch-site", "same-origin").lower() in ("same-origin", "none")
    try:
        got = urlsplit(origin).netloc.lower()
    except ValueError:
        return False
    hosts = {h.strip().lower() for h in (headers.get("x-forwarded-host", ""), headers.get("host", "")) if h}
    return bool(got) and got in hosts


def _loopback_name(host: str) -> bool:
    """'127.0.0.1:8765', 'localhost', '[::1]:8765' -> True; 'evil.example:8765' -> False."""
    host = (host or "").strip().lower()
    if host.startswith("["):                       # [::1]:8765
        host = host[1:].split("]", 1)[0]
    elif host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host in LOOPBACK


def browser_ok(headers) -> bool:
    """Not a request a web page on another site made the browser send."""
    origin = headers.get("origin")
    if origin is not None:
        if origin == "null":                      # sandboxed iframes, data: URLs
            return False
        try:
            if not _loopback_name(urlsplit(origin).netloc):
                return False
        except ValueError:
            return False
    return headers.get("sec-fetch-site", "").lower() not in ("cross-site",)


# Programs that relay connections from elsewhere: an SSH -L tunnel, ngrok, cloudflared, socat, a
# netsh portproxy (it runs inside svchost), Tailscale in TCP mode... They connect from 127.0.0.1
# and can keep Host: 127.0.0.1, so loopback alone would call the far end "this laptop".
FORWARDERS = {"ssh.exe", "sshd.exe", "plink.exe", "putty.exe", "kitty.exe", "ngrok.exe", "cloudflared.exe",
              "socat.exe", "ncat.exe", "nc.exe", "nc64.exe", "frpc.exe", "chisel.exe", "bore.exe", "rathole.exe",
              "tailscaled.exe", "svchost.exe", "iphlpsvc.exe", "ssh", "sshd", "ngrok", "cloudflared", "socat", "ncat",
              "nc", "frpc", "chisel", "bore", "tailscaled"}


def peer_program(client_port: int, server_port: int) -> str | None:
    """The program at the other end of a loopback connection to us (lowercase exe name), if known."""
    try:
        import psutil

        for c in psutil.net_connections("tcp"):
            if c.laddr and c.raddr and c.laddr.port == client_port and c.raddr.port == server_port and c.pid:
                return psutil.Process(c.pid).name().lower()
    except Exception:
        return None
    return None


def is_local(client_host: str | None, headers, client_port: int | None = None, server_port: int | None = None,
             peer=peer_program) -> bool:
    if client_host not in LOOPBACK:
        return False
    if client_port and server_port and peer(client_port, server_port) in FORWARDERS:
        return False                               # a tunnel: the real caller is somewhere else
    if any(h in headers for h in PROXY_HEADERS):
        return False
    if not _loopback_name(headers.get("host", "127.0.0.1")):
        return False                               # DNS rebinding: the page's own hostname
    return browser_ok(headers)


def token_ok(expected: str, headers, query, allow_query: bool = True) -> bool:
    """Bearer header; ?token= only where a header can't be set (the WebSocket): a token in a URL
    ends up in browser history, proxies' logs and Referer headers."""
    got = ""
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        got = auth[7:].strip()
    got = got or (query.get("token", "") if allow_query else "")
    return bool(got) and hmac.compare_digest(got.encode(), expected.encode())


# ----- audio -----

def decode_wav(data: bytes) -> np.ndarray:
    """WAV bytes (PCM16, any rate, mono or stereo) -> float32 mono 16 kHz."""
    with wave.open(io.BytesIO(data), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("expected 16-bit PCM WAV")
        sr, ch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != 16000 and len(x):
        t = np.arange(0, len(x) / sr, 1 / 16000)
        x = np.interp(t, np.arange(len(x)) / sr, x).astype(np.float32)
    return x


def encode_wav(audio: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


# ----- pairing -----

def tailscale_url() -> str | None:
    """https://<machine>.<tailnet>.ts.net if Tailscale is installed and logged in."""
    exe = shutil.which("tailscale") or next((p for p in (r"C:\Program Files\Tailscale\tailscale.exe",)
                                             if Path(p).exists()), None)
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=4,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        name = (json.loads(out).get("Self") or {}).get("DNSName", "").rstrip(".")
        return f"https://{name}" if name else None
    except Exception as exc:
        log.debug("tailscale status failed: %s", exc)
        return None


def pairing_link(url: str, token: str) -> str:
    return f"max://pair?url={quote(url, safe='')}&token={quote(token, safe='')}"


def qr_svg(text: str) -> str:
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    return img.to_string(encoding="unicode")
