"""/api/devices: the devices that may use Sanae (devices.py), shown on the Privacy tab.

Asking and collecting are open (that's how a new device gets a key); listing, approving, denying
and removing only work on this laptop, and approving needs Windows Hello plus matching codes.
"""
from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from .config import ROOT

COOKIE_DAYS = 400


class DeviceAsk(BaseModel):
    name: str
    kind: str = "laptop"
    secret: str


def hello_check(name: str, code: str) -> bool:
    """Runs the approval window (`python -m sanae.devices approve`) and waits for the answer."""
    exe = Path(sys.executable).with_name("pythonw.exe")
    exe = exe if exe.exists() else Path(sys.executable)
    try:
        return subprocess.run([str(exe), "-m", "sanae.devices", "approve", name, code], cwd=str(ROOT),
                              timeout=180).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def register(app: FastAPI, rt, local, local_only, cookie_name: str):
    def devices():
        if rt.devices is None:
            raise HTTPException(503, "adding devices is off (phone.enabled in config.yaml)")
        return rt.devices

    @app.post("/api/devices/request")
    def ask(body: DeviceAsk, request: Request):
        try:
            r = devices().request(body.name, body.kind, body.secret, request.client.host if request.client else "")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except PermissionError as exc:
            raise HTTPException(429, str(exc))
        rt.bus.publish("device", {"action": "asked", "name": r.name})
        try:
            from .reminders import toast

            toast("New device", f"{r.name} wants to use Sanae. Approve it on the Privacy tab (code {r.code}).")
        except Exception:
            pass
        return {"id": r.rid, "code": r.code, "expires_s": 300}

    @app.get("/api/devices/request/{rid}")
    def collect(rid: str, secret: str, request: Request, response: Response):
        got = devices().collect(rid, secret)
        if got.get("status") == "approved":
            https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "") == "https"
            response.set_cookie(cookie_name, got["token"], max_age=COOKIE_DAYS * 86400, httponly=True,
                                samesite="strict", secure=https, path="/")
        return got

    @app.get("/api/devices")
    def listing(request: Request):
        local_only(request)
        d = devices()
        phone = [{"id": "phone", "name": "Phone (QR pairing)", "kind": "phone", "legacy": True}] if rt.token else []
        return {"devices": phone + d.list(), "requests": d.pending()}

    @app.post("/api/devices/request/{rid}/approve")
    def approve(rid: str, request: Request):
        local_only(request)
        d = devices()
        r = d.mark(rid, "approving")
        if r is None:
            raise HTTPException(404, "that request is gone (they expire after 5 minutes)")

        def run():
            if hello_check(r.name, r.code):
                d.approve(rid)
                rt.bus.publish("device", {"action": "added", "name": r.name})
            else:
                d.mark(rid, "denied")
                rt.bus.publish("device", {"action": "denied", "name": r.name})

        threading.Thread(target=run, name="device-approve", daemon=True).start()
        return {"ok": True, "checking": True}

    @app.post("/api/devices/request/{rid}/deny")
    def deny(rid: str, request: Request):
        local_only(request)
        if devices().mark(rid, "denied") is None:
            raise HTTPException(404, "no such request")
        return {"ok": True}

    @app.delete("/api/devices/{did}")
    def remove(did: str, request: Request):
        local_only(request)
        if did == "phone":
            from . import remote

            rt.token = remote.rotate_token(rt.token_file)        # the phone pairs again with the new QR
            rt.bus.publish("device", {"action": "removed", "name": "Phone"})
            return {"ok": True, "repair": True}
        if not devices().remove(did):
            raise HTTPException(404, "no such device")
        rt.bus.publish("device", {"action": "removed"})
        return {"ok": True}
