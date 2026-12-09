"""Vault tools (sanae/vault.py). None of them ever returns a value from the vault: showing one opens
the laptop's vault window, which asks for Windows Hello itself."""
from __future__ import annotations

import logging

from .registry import ToolRegistry

log = logging.getLogger(__name__)
SETUP_WAIT_S = 180


def register(reg: ToolRegistry):
    ctx = reg.context

    @reg.tool("How the last weekly security check went (secrets stored by mistake, open ports, plain files, "
              "package issues). With run=true, start a new check now.",
              params={"run": {"type": "boolean", "description": "true to run a check now"}}, required=[], direct=True)
    def security_check(run: bool = False):
        scan = getattr(ctx, "security", None)
        if scan is None:
            return "The security check is off."
        if run:
            if scan.running:
                return "A security check is already running."
            import threading

            def go():
                rep = scan.run()
                say = getattr(ctx, "announce", None)
                bad = rep["problems"]
                line = (f"Security check done: {bad} thing{'s' if bad != 1 else ''} to look at, in the Privacy tab."
                        if bad else "Security check done: nothing to worry about.")
                if callable(say):
                    say(line)
                elif scan.notify:
                    scan.notify(line)

            threading.Thread(target=go, name="security-scan-now", daemon=True).start()
            return "Running a security check now. It takes a few minutes; I'll tell you what I find."
        return scan.spoken()

    vault = getattr(ctx, "vault", None)
    if vault is None:
        return
    from .. import vault as V

    def on_phone() -> bool:
        from ..events import current_origin

        return current_origin() == "phone"

    def setup() -> str | None:
        """Runs the setup window and waits. None = ready; else what went wrong."""
        if on_phone():
            return "I set up the vault on the laptop, since it locks to your face there. Ask me at the laptop once."
        say = getattr(ctx, "speak", None)
        if callable(say):
            try:
                say("Setting up your vault. Look at the laptop camera.")
            except Exception:
                pass
        try:
            proc = V.open_window("setup")
            proc.wait(timeout=SETUP_WAIT_S)
        except Exception as exc:
            log.warning("vault setup didn't finish: %s", exc)
        return None if vault.ready else "The vault didn't get set up (the face check didn't go through)."

    @reg.tool("Set up the vault (where passwords and PINs are kept, locked behind Windows Hello).", direct=True)
    def vault_setup():
        if vault.ready:
            return "Your vault's already set up."
        problem = setup()
        return problem or "Your vault's ready. Keep that recovery code somewhere safe, off this laptop."

    @reg.tool("Save the password / PIN / code the user just told you into the vault. The value is taken from "
              "their words by the system; you only name it.",
              params={"label": {"type": "string", "description": "what it is, e.g. 'wifi password'"}}, direct=True)
    def vault_save(label: str):
        pending, vault.pending = vault.pending, None
        if not pending:
            return ("I didn't catch the value there, so nothing was saved. Say it like: save my wifi password, "
                    "it's ... (I'll lock it in the vault).")
        name, value = pending
        if not vault.ready:
            problem = setup()
            if problem:
                return problem + " I didn't keep the value."
        saved = vault.put(name, value)
        verb = "Updated" if saved["replaced"] else "Locked"
        where = "the laptop" if on_phone() else "your face"
        return f"{verb} your {saved['label']} in the vault. Only I can open it, and only with {where} saying it's you."

    @reg.tool("Show something from the vault (a saved password, PIN or code). It opens on the laptop screen "
              "after a Windows Hello face check; you never see the value.",
              params={"label": {"type": "string", "description": "e.g. 'wifi password'"}}, direct=True)
    def vault_show(label: str):
        item = vault.find(label)
        if item is None:
            names = ", ".join(i["label"] for i in vault.items())
            return f"There's no {label} in the vault." + (f" It has: {names}." if names else "")
        if on_phone():
            if vault.phones():
                return f"Open the Vault in the app (Me, then Vault) and tap {item['label']}: it opens with your fingerprint."
            return (f"Your {item['label']} is safe in the vault. To open it on your phone, link it once: "
                    f"Me, then Vault, in the app.")
        V.open_window("show", item["id"])
        return f"Look at the camera: your {item['label']} will show on the laptop screen for 30 seconds."

    @reg.tool("List what's in the vault (names only, never the values).", direct=True)
    def vault_list():
        items = vault.items()
        if not vault.ready:
            return "You don't have a vault yet. Tell me to save a password and I'll set it up."
        if not items:
            return "Your vault's empty."
        return "In your vault: " + ", ".join(i["label"] for i in items) + "."

    @reg.tool("Delete something from the vault.", params={"label": {"type": "string"}}, risky=True,
              confirm="Delete your {label} from the vault? It can't be brought back.", direct=True)
    def vault_delete(label: str):
        item = vault.find(label)
        if item is None:
            return f"There's no {label} in the vault."
        vault.delete(item["id"])
        return f"Deleted your {item['label']} from the vault."
