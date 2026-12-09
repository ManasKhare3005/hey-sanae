"""The vault: passwords, PINs and codes Sanae keeps for you, locked behind your face (Windows Hello).

Why: since the red-team round (secrets_guard.py) she never keeps a password, because she can't tell
who is asking. The vault lets her keep them anyway, safely: what it takes to read one is a live
Windows Hello check, not the right words.

How it's locked:
  - At setup a Windows Hello key is made in the laptop's TPM chip (it never leaves the chip; using
    it needs your face / PIN each time). Hello signs a fixed challenge; the signature (RSA PKCS#1
    v1.5, so the same every time) is stretched into the key that wraps the vault's X25519 private key.
  - Saving needs no face check: each item is sealed to the vault's PUBLIC key (an ephemeral X25519
    exchange + AES-GCM, with the label and id bound in as associated data).
  - Opening runs in its own process (python -m sanae.vault show <id>): that process asks Hello,
    decrypts and shows the value in a window that screenshots, screen sharing and recordings can't
    see (SetWindowDisplayAffinity WDA_EXCLUDEFROMCAPTURE). Sanae's own process, the model, the
    chat, the logs and Claude never see the value; her reply only says to check the screen.
  - A recovery code (shown once at setup) wraps the private key too, for a new laptop or a reset
    Windows: python -m sanae.vault recover.

Phones (Settings -> Vault in the app): the phone makes an RSA key in its Android Keystore that only
works after a fingerprint, and asks to be linked. The laptop shows a window with a 6-digit code
(the same one the phone shows, from the key itself) and needs Windows Hello to approve; then every
item is also sealed to that phone's key (RSA-OAEP -> AES-GCM), and new items are as they're saved.
The phone fetches the sealed item and opens it itself after the fingerprint: the laptop never
sends a readable value over the network, and the phone token alone opens nothing.

The labels ("wifi password", "bank pin") are not secret: she can say what's in the vault.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import os
import re
import secrets as pysecrets
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from .config import ROOT

log = logging.getLogger(__name__)

PATH = ROOT / "data" / "vault.json"
HELLO_NAME = "Sanae vault"
CHALLENGE = b"sanae-vault-unlock-v1"   # what Hello signs; the signature becomes the key
SHOW_SECONDS = 30


# ---------- crypto (pure, tested with a fake Hello) ----------

def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _unb64(s: str) -> bytes:
    return base64.b64decode(s)


def _hkdf(material: bytes, info: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(material)


def _seal(key: bytes, data: bytes, aad: bytes = b"") -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    return {"nonce": _b64(nonce), "ct": _b64(AESGCM(key).encrypt(nonce, data, aad))}


def _open(key: bytes, box: dict, aad: bytes = b"") -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    return AESGCM(key).decrypt(_unb64(box["nonce"]), _unb64(box["ct"]), aad)


def _recovery_key(code: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    norm = re.sub(r"[^A-Z0-9]", "", code.upper()).encode()
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(norm)


def new_recovery_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"            # no 0/O, 1/I
    raw = "".join(pysecrets.choice(alphabet) for _ in range(30))
    return "-".join(raw[i:i + 5] for i in range(0, 30, 5))


class VaultError(Exception):
    pass


def key_id(der: bytes) -> str:
    import hashlib

    return hashlib.sha256(der).hexdigest()[:16]


def link_code(der: bytes) -> str:
    """6 digits from the phone's key: the phone shows the same, so a swapped key is noticed."""
    import hashlib

    return f"{int.from_bytes(hashlib.sha256(der).digest()[:4], 'big') % 1_000_000:06d}"


def _rsa_public(public_b64: str):
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
    from cryptography.hazmat.primitives.serialization import load_der_public_key

    try:
        key = load_der_public_key(_unb64(public_b64))
    except Exception as exc:
        raise VaultError("That's not a phone key I can use.") from exc
    if not isinstance(key, RSAPublicKey) or key.key_size < 2048:
        raise VaultError("That's not a phone key I can use.")
    return key


# Android Keystore's RSA-OAEP: SHA-256, with MGF1 over SHA-1 (all it supports before Android 14)
def _oaep():
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    return padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA1()), algorithm=hashes.SHA256(), label=None)


def _seal_for_phone(public_b64: str, value: str, iid: str, label: str) -> dict:
    k = os.urandom(32)
    return {"wk": _b64(_rsa_public(public_b64).encrypt(k, _oaep())), **_seal(k, value.encode(), f"{iid}|{label}".encode())}


class Vault:
    """The vault file. `hello` has .create() and .sign(bytes) -> bytes (WindowsHello, or a fake in tests)."""

    def __init__(self, path: Path = PATH, hello=None):
        self.path = Path(path)
        self.hello = hello
        self.pending: tuple[str, str] | None = None   # (label, value) captured this turn, for vault_save
        self._lock = threading.Lock()

    # file
    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    @property
    def ready(self) -> bool:
        return bool(self._load().get("public"))

    def items(self) -> list[dict]:
        return [{"id": i["id"], "label": i["label"], "created": i.get("created", "")} for i in self._load().get("items", [])]

    def find(self, label: str) -> dict | None:
        best, score = best_item(_words(label), self.items())
        return best if score >= 0.5 else None

    # setup / keys
    def setup(self) -> str:
        """Make the Hello key and the vault's key pair. Returns the recovery code (show it once)."""
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

        self.hello.create()
        kek = _hkdf(self.hello.sign(CHALLENGE), b"sanae-vault-kek")
        priv = X25519PrivateKey.generate()
        raw = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        pub = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        code = new_recovery_code()
        salt = os.urandom(16)
        with self._lock:
            data = self._load()
            data.update({"v": 1, "public": _b64(pub), "hello": {"name": HELLO_NAME, **_seal(kek, raw, b"hello")},
                         "recovery": {"salt": _b64(salt), **_seal(_recovery_key(code, salt), raw, b"recovery")}})
            data.setdefault("items", [])
            self._save(data)
        return code

    def _private(self, recovery_code: str | None = None):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

        data = self._load()
        if not data.get("public"):
            raise VaultError("The vault isn't set up yet.")
        try:
            if recovery_code is not None:
                rec = data["recovery"]
                raw = _open(_recovery_key(recovery_code, _unb64(rec["salt"])), rec, b"recovery")
            else:
                raw = _open(_hkdf(self.hello.sign(CHALLENGE), b"sanae-vault-kek"), data["hello"], b"hello")
        except VaultError:
            raise
        except Exception as exc:
            raise VaultError("That didn't unlock the vault.") from exc
        return X25519PrivateKey.from_private_bytes(raw)

    def rekey(self, recovery_code: str):
        """New laptop / reset Windows: open with the recovery code, then lock it to this Hello."""
        priv = self._private(recovery_code)
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

        self.hello.create()
        kek = _hkdf(self.hello.sign(CHALLENGE), b"sanae-vault-kek")
        raw = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        with self._lock:
            data = self._load()
            data["hello"] = {"name": HELLO_NAME, **_seal(kek, raw, b"hello")}
            self._save(data)

    # items
    def put(self, label: str, value: str) -> dict:
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        label = clean_label(label)
        with self._lock:
            data = self._load()
            if not data.get("public"):
                raise VaultError("The vault isn't set up yet.")
            pub = X25519PublicKey.from_public_bytes(_unb64(data["public"]))
            eph = X25519PrivateKey.generate()
            eph_pub = eph.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
            key = _hkdf(eph.exchange(pub), b"sanae-vault-item" + eph_pub)
            items = data.setdefault("items", [])
            old = next((i for i in items if i["label"].lower() == label.lower()), None)
            iid = old["id"] if old else uuid.uuid4().hex[:12]
            item = {"id": iid, "label": label, "created": dt.datetime.now().isoformat(timespec="seconds"),
                    "epk": _b64(eph_pub), **_seal(key, value.encode(), f"{iid}|{label}".encode())}
            item["phones"] = {p["kid"]: _seal_for_phone(p["public"], value, iid, label) for p in data.get("phones", [])}
            data["items"] = [i for i in items if i["id"] != iid] + [item]
            self._save(data)
        return {"id": iid, "label": label, "replaced": bool(old)}

    def reveal(self, iid: str, recovery_code: str | None = None) -> tuple[str, str]:
        """(label, value). Needs Hello (or the recovery code): only the vault window process calls this."""
        item = next((i for i in self._load().get("items", []) if i["id"] == iid), None)
        if item is None:
            raise VaultError("That's not in the vault anymore.")
        return self._decrypt(item, self._private(recovery_code))

    @staticmethod
    def _decrypt(item: dict, priv) -> tuple[str, str]:
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

        eph_pub = _unb64(item["epk"])
        key = _hkdf(priv.exchange(X25519PublicKey.from_public_bytes(eph_pub)), b"sanae-vault-item" + eph_pub)
        try:
            value = _open(key, item, f"{item['id']}|{item['label']}".encode()).decode()
        except Exception as exc:
            raise VaultError("That item didn't decrypt.") from exc
        return item["label"], value

    # phones
    def phones(self) -> list[dict]:
        return [{"kid": p["kid"], "name": p.get("name", "phone"), "added": p.get("added", "")}
                for p in self._load().get("phones", [])]

    def request_link(self, public_b64: str, name: str) -> dict:
        """A phone asks to be linked: kept as pending until the laptop window approves it with Hello."""
        der = _unb64(public_b64)
        _rsa_public(public_b64)                                   # must be a real RSA key
        kid, code = key_id(der), link_code(der)
        with self._lock:
            data = self._load()
            if not data.get("public"):
                raise VaultError("The vault isn't set up yet: set it up on the laptop first.")
            data["pending_link"] = {"kid": kid, "public": public_b64, "name": clean_label(name or "phone"),
                                    "code": code, "at": dt.datetime.now().isoformat(timespec="seconds")}
            self._save(data)
        return {"kid": kid, "code": code}

    def approve_link(self, kid: str):
        """In the vault window, after the user checked the code: Hello, then seal every item for the phone."""
        data = self._load()
        pending = data.get("pending_link") or {}
        if pending.get("kid") != kid:
            raise VaultError("That link request isn't waiting anymore.")
        priv = self._private()
        sealed = {}
        for item in data.get("items", []):
            _, value = self._decrypt(item, priv)
            sealed[item["id"]] = _seal_for_phone(pending["public"], value, item["id"], item["label"])
        with self._lock:
            data = self._load()
            data["phones"] = [p for p in data.get("phones", []) if p["kid"] != kid] + [
                {"kid": kid, "public": pending["public"], "name": pending["name"],
                 "added": dt.datetime.now().isoformat(timespec="seconds")}]
            for item in data.get("items", []):
                if item["id"] in sealed:
                    item.setdefault("phones", {})[kid] = sealed[item["id"]]
            data.pop("pending_link", None)
            self._save(data)

    def cancel_link(self):
        with self._lock:
            data = self._load()
            if data.pop("pending_link", None) is not None:
                self._save(data)

    def unlink(self, kid: str) -> bool:
        with self._lock:
            data = self._load()
            before = len(data.get("phones", []))
            data["phones"] = [p for p in data.get("phones", []) if p["kid"] != kid]
            for item in data.get("items", []):
                item.get("phones", {}).pop(kid, None)
            self._save(data)
            return len(data["phones"]) != before

    def sealed_for(self, iid: str, kid: str) -> dict | None:
        """What the phone gets: only openable with its fingerprint-locked key."""
        item = next((i for i in self._load().get("items", []) if i["id"] == iid), None)
        box = (item or {}).get("phones", {}).get(kid)
        return {"id": iid, "label": item["label"], "aad": f"{iid}|{item['label']}", **box} if box else None

    def delete(self, iid: str) -> bool:
        with self._lock:
            data = self._load()
            items = data.get("items", [])
            data["items"] = [i for i in items if i["id"] != iid]
            self._save(data)
            return len(data["items"]) != len(items)

    # what the user said
    def route(self, text: str) -> tuple[str, dict] | None:
        """A vault request in the user's own (un-redacted) words -> (tool, args). A save keeps the
        value in self.pending (never in the args, so it can't reach the model or the chat)."""
        return vault_route(text, self)


# ---------- Windows Hello ----------

class WindowsHello:
    """A Hello key in the TPM. create() and sign() each show the Windows Security face / PIN prompt."""

    def __init__(self, name: str = HELLO_NAME):
        self.name = name

    @staticmethod
    def supported() -> bool:
        try:
            import asyncio

            from winrt.windows.security.credentials import KeyCredentialManager

            async def go():
                return await KeyCredentialManager.is_supported_async()

            return bool(asyncio.run(go()))
        except Exception:
            return False

    def create(self):
        import asyncio

        from winrt.windows.security.credentials import KeyCredentialCreationOption, KeyCredentialManager, KeyCredentialStatus

        async def go():
            res = await KeyCredentialManager.request_create_async(self.name, KeyCredentialCreationOption.REPLACE_EXISTING)
            if res.status != KeyCredentialStatus.SUCCESS:
                raise VaultError(_status_text(res.status))

        asyncio.run(go())

    def sign(self, data: bytes) -> bytes:
        import asyncio

        from winrt.windows.security.credentials import KeyCredentialManager, KeyCredentialStatus
        from winrt.windows.security.cryptography import CryptographicBuffer

        async def go() -> bytes:
            opened = await KeyCredentialManager.open_async(self.name)
            if opened.status != KeyCredentialStatus.SUCCESS:
                raise VaultError(_status_text(opened.status))
            res = await opened.credential.request_sign_async(CryptographicBuffer.create_from_byte_array(bytes(data)))
            if res.status != KeyCredentialStatus.SUCCESS:
                raise VaultError(_status_text(res.status))
            return bytes(CryptographicBuffer.copy_to_byte_array(res.result))

        return asyncio.run(go())


def _status_text(status) -> str:
    name = getattr(status, "name", str(status)).lower()
    if "cancel" in name:
        return "The face check was cancelled."
    if "not_found" in name or "notfound" in name:
        return "This laptop's Windows Hello key for the vault is gone (Windows reset?). Use the recovery code."
    return f"Windows Hello said no ({name})."


# ---------- what the user said ----------

STOP = {"my", "the", "our", "a", "an", "for", "of", "to", "is", "in", "on", "that", "this", "and", "me", "please",
        "remember", "save", "store", "keep", "put", "add", "lock", "vault", "safe", "it", "what", "whats", "what's",
        "show", "tell", "give", "open", "read", "need", "from", "into", "inside", "your", "can", "you", "i", "do"}
SAVE = re.compile(r"\b(remember|save|store|keep|stash|lock (it )?(away|up)|put|add|note down|write down|hold on to)\b", re.I)
QUESTION = re.compile(r"^\W*(what|whats|what's|where|which|do you|did i|have i|can you (tell|show|give)|tell me|show me|"
                      r"give me|read (me|out)|open|i need|i forgot|remind me)\b", re.I)
SHOW = re.compile(r"\b(what('?s| is| was)|tell me|show( me)?|give me|read( me| out)?|need|forgot|remind me( of)?|open|look up|pull up)\b", re.I)
DELETE = re.compile(r"\b(delete|remove|forget|erase|drop|take out|get rid of)\b", re.I)
LIST = re.compile(r"\b(what'?s|what is|anything|list|show( me)?)\b.{0,20}\b(in|inside) (my|the|your) vault\b|\bvault\b.{0,12}\b(list|contents)\b", re.I)
SETUP = re.compile(r"\b(set ?up|make|create|start)\b.{0,10}\b(my |a |the )?vault\b", re.I)
GENERIC = re.compile(r"\b(?:my|the|our)\s+(?P<label>[\w' -]{2,40}?)\s+(?:is|=|:)\s+[\"'“]?(?P<value>[^\s\"'”]{3,80})", re.I)


# What kind of secret it is: "netflix pin" must not pick "laptop pin" just because both are PINs
KINDS = {"pin", "pins", "password", "passwords", "passcode", "code", "codes", "key", "keys", "login", "number",
         "secret", "pw", "pass", "phrase"}
ASK_SECRET = re.compile(r"\b(?:what'?s|what is|what was|show(?: me)?|tell me|give me|read me|i forgot|i need)\b.{0,15}?"
                        r"\bmy\s+(?P<label>[\w' -]{2,30}?\s+(?:password|pin|passcode|code|login))\b", re.I)


def best_item(said: set[str], items: list[dict]) -> tuple[dict | None, float]:
    """The item whose label words were said most completely (a match on the kind word alone doesn't count)."""
    best, score = None, 0.0
    for item in items:
        have = _words(item["label"])
        if not have:
            continue
        distinct = have - KINDS
        if distinct and not (said & distinct):
            continue
        s = len(said & have) / len(have)
        if s > score:
            best, score = item, s
    return best, score


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 1}


def clean_label(label: str) -> str:
    label = re.sub(r"\s+", " ", re.sub(r"[^\w' -]", " ", label or "")).strip(" -'")
    return label[:40] or "secret"


def capture(text: str) -> tuple[str, str] | None:
    """(label, value) of the secret in a save request, from the user's own words."""
    from . import secrets_guard as sg

    for rx in (sg._QUOTED, sg._KEYED, sg._DIGITS):
        for m in rx.finditer(text):
            value = m.group("value").rstrip(".!?)")
            if not value or sg.MARK in value:
                continue
            key = text[m.start():m.start("glue")].strip()
            before = re.split(r"\b(?:my|the|our|that|for|is|remember|save|store|keep|put|add)\b|[,.;:!?]",
                              text[:m.start()], flags=re.I)[-1]
            qual = " ".join(before.split()[-3:])
            return clean_label(f"{qual} {key}".strip()), value
    m = sg._ENV.search(text)
    if m:
        return clean_label(re.sub(r"[_.=:\"']+", " ", m.group("key"))), m.group("value")
    if re.search(r"\bvault\b", text, re.I) and (g := GENERIC.search(text)):
        return clean_label(g.group("label")), g.group("value").rstrip(".!?)")
    return None


def vault_route(text: str, vault: Vault) -> tuple[str, dict] | None:
    text = (text or "").strip()
    if not text:
        return None
    if SETUP.search(text) and not vault.ready:
        return "vault_setup", {}
    if LIST.search(text):
        return "vault_list", {}
    asked = QUESTION.search(text) or text.endswith("?")
    if SAVE.search(text) and not asked:
        got = capture(text)
        if got:
            vault.pending = got
            return "vault_save", {"label": got[0]}
    best, score = best_item(_words(text), vault.items())
    if best is None or score < 1.0 and not (score >= 0.5 and re.search(r"\bvault\b", text, re.I)):
        # Not in the vault but clearly asking for a password/PIN: the tool says it isn't there
        # (the model otherwise answers from nowhere)
        if vault.ready and not DELETE.search(text) and (m := ASK_SECRET.search(text)):
            return "vault_show", {"label": m.group("label").strip()}
        return None
    if DELETE.search(text):
        return "vault_delete", {"label": best["label"]}
    if asked or SHOW.search(text):
        return "vault_show", {"label": best["label"]}
    return None


# ---------- the window (its own process) ----------

def open_window(action: str, iid: str = "") -> subprocess.Popen:
    """Start the vault window (pythonw, so no console). It asks Hello itself."""
    exe = Path(sys.executable).with_name("pythonw.exe")
    exe = exe if exe.exists() else Path(sys.executable)
    return subprocess.Popen([str(exe), "-m", "sanae.vault", action, *([iid] if iid else [])], cwd=str(ROOT))


def _no_capture(hwnd: int):
    """Screenshots, screen sharing and recordings see nothing (black) where this window is."""
    try:
        import ctypes

        WDA_EXCLUDEFROMCAPTURE = 0x11
        if not ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
            ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x1)    # WDA_MONITOR on older Windows
    except Exception as exc:
        log.warning("couldn't hide the vault window from capture: %s", exc)


def copy_private(text: str):
    """Clipboard copy that stays out of clipboard history and cloud sync, like password managers."""
    import win32clipboard as cb

    cb.OpenClipboard()
    try:
        cb.EmptyClipboard()
        cb.SetClipboardText(text, cb.CF_UNICODETEXT)
        zero = (0).to_bytes(4, "little")
        for fmt in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory",
                    "CanUploadToCloudClipboard"):
            cb.SetClipboardData(cb.RegisterClipboardFormat(fmt), zero)
    finally:
        cb.CloseClipboard()


def clear_clipboard_if(text: str):
    import win32clipboard as cb

    try:
        cb.OpenClipboard()
        try:
            if cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT) and cb.GetClipboardData(cb.CF_UNICODETEXT) == text:
                cb.EmptyClipboard()
        finally:
            cb.CloseClipboard()
    except Exception:
        pass


def _window(action: str, iid: str = "") -> int:
    import tkinter as tk

    BG, FG, DIM, ACCENT = "#0b1220", "#e6edf6", "#8a97ab", "#22d3ee"
    root = tk.Tk()
    root.title("Sanae vault")
    root.configure(bg=BG)
    root.attributes("-topmost", True)
    root.resizable(False, False)
    w, h = 420, 230
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    root.update_idletasks()
    _no_capture(int(root.wm_frame(), 16))
    title = tk.Label(root, text="Sanae's vault", bg=BG, fg=ACCENT, font=("Segoe UI Semibold", 13))
    title.pack(pady=(18, 4))
    msg = tk.Label(root, text="Look at the camera (Windows Hello) to open it.", bg=BG, fg=DIM,
                   font=("Segoe UI", 10), wraplength=380, justify="center")
    msg.pack()
    value_box = tk.Label(root, text="", bg=BG, fg=FG, font=("Consolas", 16), wraplength=390)
    value_box.pack(pady=12)
    buttons = tk.Frame(root, bg=BG)
    buttons.pack()
    result = {"code": 1, "value": None}

    def close(_e=None):
        if result["value"]:
            clear_clipboard_if(result["value"])
        root.destroy()

    def button(text, cmd):
        b = tk.Button(buttons, text=text, command=cmd, bg="#14203a", fg=FG, activebackground="#1d2d50",
                      activeforeground=FG, relief="flat", padx=14, pady=4, font=("Segoe UI", 10))
        b.pack(side="left", padx=6)
        return b

    root.bind("<Escape>", close)
    root.protocol("WM_DELETE_WINDOW", close)
    vault = Vault(hello=WindowsHello())

    def countdown(n):
        if n <= 0:
            return close()
        msg.config(text=f"Closes in {n} s. Hidden from screenshots and screen sharing.")
        root.after(1000, countdown, n - 1)

    def done(ok: bool, label: str = "", value: str = "", error: str = ""):
        if not ok:
            msg.config(text=error or "That didn't work.", fg="#f87171")
            button("Close", close)
            root.after(8000, close)
            return
        result["code"] = 0
        if action == "link":
            title.config(text="Phone linked")
            msg.config(text="It can open the vault now, after your fingerprint on it.", fg=DIM)
            button("Close", close)
            root.after(6000, close)
            return
        if action == "setup":
            title.config(text="Vault ready. Your recovery code:")
            value_box.config(text=value, font=("Consolas", 13))
            msg.config(text="Write it down somewhere safe (not on this laptop). It's the only way back in after a "
                            "Windows reset or on a new laptop. It won't be shown again.", fg=DIM)
            button("I wrote it down", close)
            return
        result["value"] = value
        title.config(text=label)
        value_box.config(text=value)

        def copy():
            copy_private(value)
            root.after(30000, clear_clipboard_if, value)
            msg.config(text="Copied (kept out of clipboard history; cleared in 30 s).")

        button("Copy", copy)
        button("Close", close)
        countdown(SHOW_SECONDS)

    def work():
        try:
            if action == "link":
                vault.approve_link(iid)
                root.after(0, done, True)
            elif action == "setup":
                code = vault.setup()
                root.after(0, done, True, "", code)
            else:
                label, value = vault.reveal(iid)
                root.after(0, done, True, label, value)
        except Exception as exc:
            log.warning("vault %s failed: %s", action, exc)
            root.after(0, done, False, "", "", str(exc) if isinstance(exc, VaultError) else "That didn't work.")

    start = lambda: threading.Thread(target=work, daemon=True).start()   # noqa: E731
    pending = vault._load().get("pending_link") or {}
    if action == "link":
        if pending.get("kid") != iid:
            msg.config(text="That link request isn't waiting anymore.")
            button("Close", close)
        else:
            title.config(text=f"Link “{pending.get('name', 'phone')}” to your vault?")
            value_box.config(text=pending.get("code", ""))
            msg.config(text="Only if your phone shows this same code. Then look at the camera.")

            def approve():
                for b in buttons.winfo_children():
                    b.destroy()
                msg.config(text="Look at the camera (Windows Hello).")
                value_box.config(text="")
                start()

            def deny():
                vault.cancel_link()
                close()

            button("It matches", approve)
            button("Cancel", deny)
    else:
        root.after(150, start)
    root.mainloop()
    return result["code"]


def _recover_cli() -> int:
    code = input("Recovery code: ")
    v = Vault(hello=WindowsHello())
    v.rekey(code)
    print("The vault is locked to this laptop's Windows Hello again.")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["recover"]:
        sys.exit(_recover_cli())
    if args[:1] in (["setup"], ["show"], ["link"]):
        sys.exit(_window(args[0], args[1] if len(args) > 1 else ""))
    print("usage: python -m sanae.vault setup | show <id> | link <kid> | recover")
    sys.exit(2)
