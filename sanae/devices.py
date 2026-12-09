"""Other devices that use Sanae: one key per device, approved with your face, removable one by one.

This laptop runs Sanae; the old laptop (its browser, or `python -m sanae.client`), and later
anything else, only talk to her through the API over Tailscale. The phone keeps its QR pairing
(the original token, listed here as "Phone"; removing it makes a new one, so the phone pairs again).

Adding a device:
  1. The device asks: POST /api/devices/request {name, kind, secret}. No key needed for this; it
     gets a request id and shows a 6-digit code. At most 3 waiting, 10 asks an hour.
  2. On this laptop the Privacy tab shows the request with the same code. Approve runs Windows Hello
     and a window asking whether the codes match (`python -m sanae.devices approve <name> <code>`).
  3. The device collects its key once: GET /api/devices/request/<id>?secret=<its secret>. Only the
     one that asked knows the secret; the key is dropped from memory after collection or 5 minutes.

Keys are stored as SHA-256 only (data/devices.json); a removed device is refused at once.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

REQUEST_TTL_S = 5 * 60
MAX_PENDING = 3
MAX_PER_HOUR = 10
SEEN_EVERY_S = 60
KINDS = ("laptop", "browser", "phone", "tablet", "other")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class Request:
    rid: str
    name: str
    kind: str
    code: str
    secret_hash: str
    created: float
    status: str = "pending"          # pending / approving / approved / denied / expired
    token: str = ""                  # held only until the device collects it
    device_id: str = ""
    ip: str = ""


@dataclass
class Devices:
    path: Path
    clock: callable = time.time
    lock: threading.Lock = field(default_factory=threading.Lock)
    requests: dict = field(default_factory=dict)
    asks: list = field(default_factory=list)

    def __post_init__(self):
        self.path = Path(self.path)
        self._data = self._load()

    # ----- storage -----
    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"devices": []}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def list(self) -> list[dict]:
        with self.lock:
            return [{k: v for k, v in d.items() if k != "token_hash"} for d in self._data["devices"]]

    # ----- asking -----
    def request(self, name: str, kind: str, secret: str, ip: str = "") -> Request:
        name = " ".join(str(name or "").split())[:40] or "A device"
        kind = kind if kind in KINDS else "other"
        if len(secret or "") < 16:
            raise ValueError("send a random secret (16+ characters) to collect the key with")
        now = self.clock()
        with self.lock:
            self._expire(now)
            self.asks = [t for t in self.asks if now - t < 3600]
            if len(self.asks) >= MAX_PER_HOUR:
                raise PermissionError("too many requests; try again later")
            if sum(r.status in ("pending", "approving") for r in self.requests.values()) >= MAX_PENDING:
                raise PermissionError("too many devices are already waiting; approve or deny them first")
            self.asks.append(now)
            r = Request(secrets.token_urlsafe(12), name, kind, f"{secrets.randbelow(10**6):06d}", _hash(secret), now, ip=ip)
            self.requests[r.rid] = r
            return r

    def pending(self) -> list[dict]:
        with self.lock:
            self._expire(self.clock())
            return [{"id": r.rid, "name": r.name, "kind": r.kind, "code": r.code, "ip": r.ip, "status": r.status,
                     "asked": int(r.created)} for r in self.requests.values() if r.status in ("pending", "approving")]

    def _expire(self, now: float):
        for rid, r in list(self.requests.items()):
            if now - r.created > REQUEST_TTL_S:
                if r.status in ("pending", "approving", "approved"):
                    r.status, r.token = "expired", ""
                if now - r.created > 2 * REQUEST_TTL_S:
                    del self.requests[rid]

    def mark(self, rid: str, status: str) -> Request | None:
        with self.lock:
            r = self.requests.get(rid)
            if r is None or r.status not in ("pending", "approving"):
                return None
            r.status = status
            return r

    def approve(self, rid: str) -> Request | None:
        """Make the device's key (after the Hello check passed)."""
        token = secrets.token_urlsafe(32)
        with self.lock:
            self._expire(self.clock())
            r = self.requests.get(rid)
            if r is None or r.status not in ("pending", "approving"):
                return None
            did = secrets.token_hex(6)
            self._data["devices"].append({"id": did, "name": r.name, "kind": r.kind, "token_hash": _hash(token),
                                          "added": int(self.clock()), "last_seen": 0, "ip": r.ip})
            self._save()
            r.status, r.token, r.device_id = "approved", token, did
            return r

    def collect(self, rid: str, secret: str) -> dict:
        with self.lock:
            self._expire(self.clock())
            r = self.requests.get(rid)
            if r is None or not hmac.compare_digest(r.secret_hash, _hash(secret or "")):
                return {"status": "unknown"}
            if r.status == "approved" and r.token:
                token, r.token, r.status = r.token, "", "collected"
                return {"status": "approved", "token": token, "device": r.device_id, "name": r.name}
            return {"status": r.status}

    # ----- using -----
    def check(self, token: str) -> dict | None:
        if not token:
            return None
        h = _hash(token)
        with self.lock:
            for d in self._data["devices"]:
                if hmac.compare_digest(d["token_hash"], h):
                    now = self.clock()
                    if now - d.get("last_seen", 0) > SEEN_EVERY_S:
                        d["last_seen"] = int(now)
                        try:
                            self._save()
                        except OSError:
                            pass
                    return {k: v for k, v in d.items() if k != "token_hash"}
        return None

    def remove(self, did: str) -> bool:
        with self.lock:
            before = len(self._data["devices"])
            self._data["devices"] = [d for d in self._data["devices"] if d["id"] != did]
            if len(self._data["devices"]) == before:
                return False
            self._save()
            return True


# ----- the approval window on this laptop -----

def confirm_window(name: str, code: str) -> bool:
    """Windows Hello, then 'Does <name> show this code?' in a window screen capture can't see."""
    import asyncio
    import tkinter as tk

    async def verify() -> bool:
        from winrt.windows.security.credentials.ui import UserConsentVerificationResult, UserConsentVerifier

        res = await UserConsentVerifier.request_verification_async(f"Let {name} use Sanae")
        return res == UserConsentVerificationResult.VERIFIED

    if not asyncio.run(verify()):
        return False
    from .vault import _no_capture

    answer = {"ok": False}
    root = tk.Tk()
    root.title("Sanae: new device")
    root.attributes("-topmost", True)
    root.configure(bg="#1d1320", padx=28, pady=22)
    tk.Label(root, text=f"{name} wants to use Sanae.", fg="#f5d9e6", bg="#1d1320", font=("Segoe UI", 13)).pack()
    tk.Label(root, text="Does it show this code?", fg="#c9a9b9", bg="#1d1320", font=("Segoe UI", 11)).pack(pady=(6, 2))
    tk.Label(root, text=f"{code[:3]} {code[3:]}", fg="#ff9ec7", bg="#1d1320", font=("Consolas", 30, "bold")).pack(pady=8)
    row = tk.Frame(root, bg="#1d1320")
    row.pack(pady=(8, 0))

    def done(ok: bool):
        answer["ok"] = ok
        root.destroy()

    tk.Button(row, text="It matches", command=lambda: done(True), padx=14).pack(side="left", padx=6)
    tk.Button(row, text="Cancel", command=lambda: done(False), padx=14).pack(side="left", padx=6)
    root.after(60_000, lambda: done(False))
    root.update()
    _no_capture(int(root.wm_frame(), 16))
    root.mainloop()
    return answer["ok"]


def main(argv: list[str] | None = None) -> int:
    import sys

    args = argv if argv is not None else sys.argv[1:]
    if len(args) == 3 and args[0] == "approve":
        return 0 if confirm_window(args[1], args[2]) else 1
    print("usage: python -m sanae.devices approve <name> <code>")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
