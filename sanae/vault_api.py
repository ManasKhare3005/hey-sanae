"""/api/vault: the vault buttons in the dashboard and the phone app (sanae/vault.py).

No route ever returns a readable value. The laptop's buttons open the vault window (Windows Hello,
hidden from screen capture); a linked phone gets the item sealed to its fingerprint-locked key and
opens it itself. Deleting, unlinking and setting up only work from the laptop.
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel


class VaultItem(BaseModel):
    label: str
    value: str


class LinkBody(BaseModel):
    public_key: str        # base64 DER (X.509 SubjectPublicKeyInfo) of the phone's Keystore RSA key
    name: str = "phone"


def register(app: FastAPI, rt, local, local_only):
    def vault():
        v = getattr(rt.ctx, "vault", None)
        if v is None:
            raise HTTPException(503, "the vault needs Windows Hello on the laptop")
        return v

    def window(action: str, arg: str = ""):
        from . import vault as V

        V.open_window(action, arg)

    @app.get("/api/vault")
    def vault_info(kid: str = ""):
        v = vault()
        phones = v.phones()
        return {"ready": v.ready, "items": v.items(), "phones": phones,
                "linked": bool(kid) and any(p["kid"] == kid for p in phones)}

    @app.post("/api/vault/items")
    def vault_add(body: VaultItem):
        v = vault()
        if not v.ready:
            raise HTTPException(409, "set the vault up on the laptop first")
        if not body.value.strip() or len(body.value) > 2000:
            raise HTTPException(400, "nothing to save")
        saved = v.put(body.label, body.value)
        rt.bus.publish("vault", {"action": "saved", "label": saved["label"]})
        return {"id": saved["id"], "label": saved["label"], "replaced": saved["replaced"]}

    @app.delete("/api/vault/items/{iid}")
    def vault_delete(iid: str, request: Request):
        local_only(request)
        if not vault().delete(iid):
            raise HTTPException(404, "not in the vault")
        rt.bus.publish("vault", {"action": "deleted"})
        return {"ok": True}

    @app.post("/api/vault/setup")
    def vault_setup(request: Request):
        local_only(request)
        if vault().ready:
            return {"ok": True, "ready": True}
        window("setup")
        return {"ok": True, "ready": False}

    @app.post("/api/vault/show/{iid}")
    def vault_show(iid: str, request: Request):
        local_only(request)
        if not any(i["id"] == iid for i in vault().items()):
            raise HTTPException(404, "not in the vault")
        window("show", iid)
        return {"ok": True}

    @app.post("/api/vault/link")
    def vault_link(body: LinkBody):
        from .vault import VaultError

        try:
            got = vault().request_link(body.public_key, body.name)
        except VaultError as exc:
            raise HTTPException(400, str(exc))
        window("link", got["kid"])            # approving needs the user's face at the laptop
        return got

    @app.delete("/api/vault/phones/{kid}")
    def vault_unlink(kid: str, request: Request):
        local_only(request)
        if not vault().unlink(kid):
            raise HTTPException(404, "no such phone")
        return {"ok": True}

    # ----- the weekly security check (securityscan.py) -----
    @app.get("/api/security")
    def security_report():
        s = getattr(rt.ctx, "security", None)
        return {"enabled": s is not None, "running": bool(s and s.running), "last": s.last() if s else None}

    @app.post("/api/security/scan")
    def security_scan(request: Request):
        local_only(request)
        s = getattr(rt.ctx, "security", None)
        if s is None:
            raise HTTPException(503, "the security check is off (security_scan.enabled in config.yaml)")
        if not s.running:
            import threading

            threading.Thread(target=s.run, name="security-scan-now", daemon=True).start()
        return {"ok": True, "running": True}

    @app.get("/api/vault/items/{iid}/sealed")
    def vault_sealed(iid: str, kid: str):
        box = vault().sealed_for(iid, kid)
        if box is None:
            raise HTTPException(404, "this phone isn't linked to the vault (or that item is gone)")
        return box
