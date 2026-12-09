"""Nightly backup of everything she keeps about you two, so a dead disk doesn't take it with it.

  - Once a day (the first check after 4 AM, or at start-up if the last one is older than a day):
    the databases (sanae.db: chats, diary, journal, sketches, lists...; course.db) are copied with
    SQLite's online backup (safe while she's running) into one zip per day, with a few small files
    (persona.yaml, the voice profile, the avatar position).
  - Photos and voice notes (data/scrapbook, data/voicenotes) are mirrored into <folder>/files:
    only new or changed files are copied, and a file you deleted is deleted there too (so "forget"
    really forgets).
  - Kept: every day for `keep_days` (60), then the first backup of each month for good.
  - Where: backup.folder in config.yaml; empty = OneDrive\\Sanae Backups when OneDrive is set up
    (so it leaves the laptop), else data/backups.
  - Never copied: secrets.yaml, the phone token, the browser profile.

Encrypted (2026-12-08): every zip and mirrored file is AES-256-GCM encrypted (.enc), so the
OneDrive copy is unreadable without the key. The key comes from a recovery code made once
(backup-key.json in the backup folder holds its salt and a check value, not the key); Sanae keeps
the key in Windows Credential Manager so the nightly backup runs on its own. The code is shown
once, after a Windows Hello check, from the dashboard's Privacy tab (or: python -m sanae.backup
show-code). On a new laptop: python -m sanae.backup unlock (asks for the code), then restore.
Old unencrypted zips and mirrored files are encrypted / replaced on the first run.

Restore (with Sanae closed): python -m sanae.backup restore 2026-10-27   (or: list)
The current files are kept next to the restored ones as *.before-restore.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import json
import zipfile
from pathlib import Path

from .config import ROOT, resolve_path

log = logging.getLogger(__name__)
DATABASES = ["data/sanae.db", "data/course.db"]
SMALL_FILES = ["persona.yaml", "data/voice_profile.npy", "data/avatar-position.json", "data/wake_keywords.txt",
               "data/interrupt_keywords.txt", "data/vault.json"]   # vault: encrypted
FOLDERS = ["data/scrapbook", "data/voicenotes"]
KEEP_DAYS = 60
DAY_STARTS = 4                     # a "day" for backups starts at 4 AM, like the diary


MAGIC = b"SNB1"
KEY_FILE = "backup-key.json"
KEY_NAME = "backup_key"                    # credstore names
CODE_NAME = "backup_recovery_code"         # kept until the user has seen it


def seal(key: bytes, data: bytes, name: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC + name.encode())


def unseal(key: bytes, blob: bytes, name: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if blob[:4] != MAGIC:
        raise ValueError("not a Sanae backup file")
    return AESGCM(key).decrypt(blob[4:16], blob[16:], MAGIC + name.encode())


def key_from_code(code: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    norm = "".join(c for c in code.upper() if c.isalnum()).encode()
    return Scrypt(salt=salt, length=32, n=2 ** 17, r=8, p=1).derive(norm)


def _check(key: bytes) -> str:
    import hashlib
    import hmac

    return hmac.new(key, b"sanae-backup-check", hashlib.sha256).hexdigest()


class BackupKeys:
    """The backup key: made from a recovery code; kept in `store` (credstore) for the nightly run."""

    def __init__(self, folder: Path, store):
        self.folder, self.store = Path(folder), store

    def _meta(self) -> dict:
        try:
            return json.loads((self.folder / KEY_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def key(self) -> bytes:
        """The key, making one (and its recovery code) the first time. Raises if the backups were
        locked with a code this laptop doesn't have the key for (python -m sanae.backup unlock)."""
        import base64

        meta, stored = self._meta(), self.store.get(KEY_NAME)
        if stored:
            key = base64.b64decode(stored)
            if not meta:
                self._write_meta(None, key)
                return key
            if meta.get("check") == _check(key):
                return key
        if meta:
            raise RuntimeError("the backups are locked with a recovery code this laptop doesn't have: "
                               "run python -m sanae.backup unlock")
        from .vault import new_recovery_code

        code = new_recovery_code()
        salt = os.urandom(16)
        key = key_from_code(code, salt)
        self.store.put(KEY_NAME, base64.b64encode(key).decode())
        self.store.put(CODE_NAME, code)                  # until it's been shown once
        self._write_meta(salt, key)
        return key

    def _write_meta(self, salt: bytes | None, key: bytes):
        import base64

        self.folder.mkdir(parents=True, exist_ok=True)
        meta = {"v": 1, "salt": base64.b64encode(salt).decode() if salt else "", "check": _check(key),
                "note": "Sanae's backups are encrypted. Unlock with your recovery code: python -m sanae.backup unlock"}
        (self.folder / KEY_FILE).write_text(json.dumps(meta, indent=1), encoding="utf-8")

    def unlock(self, code: str) -> bool:
        import base64

        meta = self._meta()
        if not meta.get("salt"):
            return False
        key = key_from_code(code, base64.b64decode(meta["salt"]))
        if _check(key) != meta.get("check"):
            return False
        self.store.put(KEY_NAME, base64.b64encode(key).decode())
        return True

    def pending_code(self) -> str | None:
        return self.store.get(CODE_NAME)

    def code_seen(self):
        self.store.delete(CODE_NAME)


def default_folder() -> Path:
    od = os.environ.get("OneDrive") or os.environ.get("OneDriveConsumer")
    if od and Path(od).is_dir():
        return Path(od) / "Sanae Backups"
    return ROOT / "data" / "backups"


def day_of(t: dt.datetime) -> str:
    return (t - dt.timedelta(hours=DAY_STARTS)).date().isoformat()


class Backup:
    def __init__(self, folder: str | Path | None = None, keep_days: int = KEEP_DAYS, root: Path = ROOT,
                 clock=time.time, databases=DATABASES, small_files=SMALL_FILES, folders=FOLDERS, keys=None):
        self.folder = Path(folder) if folder else default_folder()
        if not self.folder.is_absolute():
            self.folder = resolve_path(str(self.folder))
        self.keep_days, self.root, self.clock = keep_days, root, clock
        self.databases, self.small_files, self.folders = databases, small_files, folders
        self.keys = keys                       # BackupKeys: encrypted; None = plain zips (tests, no Windows)
        self.lock = threading.Lock()
        self.last_error = ""
        self._stop = threading.Event()

    # ----- making one -----
    def zips(self) -> list[Path]:
        if not self.folder.is_dir():
            return []
        return sorted([*self.folder.glob("sanae-????-??-??.zip"), *self.folder.glob("sanae-????-??-??.zip.enc")],
                      key=lambda p: p.name)

    @staticmethod
    def day_of_file(p: Path) -> str:
        return p.name.removeprefix("sanae-")[:10]

    def latest(self) -> str | None:
        z = self.zips()
        return self.day_of_file(z[-1]) if z else None

    def encrypt_old(self, key: bytes) -> int:
        """Plain zips from before encryption: sealed, then the plain copy deleted."""
        n = 0
        for z in self.folder.glob("sanae-????-??-??.zip") if self.folder.is_dir() else []:
            enc = z.with_name(z.name + ".enc")
            part = enc.with_name(enc.name + ".part")
            part.write_bytes(seal(key, z.read_bytes(), z.name))
            part.replace(enc)
            z.unlink()
            n += 1
        return n

    def due(self) -> bool:
        return self.latest() != day_of(dt.datetime.fromtimestamp(self.clock()))

    def run(self) -> dict:
        """Back up now (today's zip is replaced if there is one). Returns what was done."""
        with self.lock:
            day = day_of(dt.datetime.fromtimestamp(self.clock()))
            self.folder.mkdir(parents=True, exist_ok=True)
            key = self.keys.key() if self.keys is not None else None
            target = self.folder / f"sanae-{day}.zip"
            part = target.with_suffix(".zip.part")
            with tempfile.TemporaryDirectory(prefix="sanae-backup-") as tmp:
                with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
                    for rel in self.databases:
                        src = self.root / rel
                        if not src.is_file():
                            continue
                        copy = Path(tmp) / Path(rel).name
                        snapshot(src, copy)
                        z.write(copy, rel)
                    for rel in self.small_files:
                        src = self.root / rel
                        if src.is_file():
                            z.write(src, rel)
            if key is not None:
                enc = target.with_name(target.name + ".enc")
                sealed = enc.with_name(enc.name + ".part")
                sealed.write_bytes(seal(key, part.read_bytes(), target.name))
                part.unlink()
                sealed.replace(enc)
                target.unlink(missing_ok=True)
                target = enc
                self.encrypt_old(key)
            else:
                part.replace(target)
            copied, removed = self.mirror(key)
            pruned = self.prune()
            self.last_error = ""
            info = {"day": day, "file": str(target), "kb": target.stat().st_size // 1024, "copied": copied,
                    "removed": removed, "pruned": pruned}
            log.info("backup: %s", info)
            return info

    def mirror(self, key: bytes | None = None) -> tuple[int, int]:
        """Photos and voice notes: copy new / changed files, delete ones that are gone here.
        With a key each is stored sealed as <name>.enc (its mtime copied, to spot changes)."""
        copied = removed = 0
        for rel in self.folders:
            src_dir, dst_dir = self.root / rel, self.folder / "files" / rel
            have = set()
            if src_dir.is_dir():
                for src in src_dir.rglob("*"):
                    if not src.is_file():
                        continue
                    sub = src.relative_to(src_dir)
                    st = src.stat()
                    if key is not None:
                        sub_enc = sub.with_name(sub.name + ".enc")
                        have.add(sub_enc)
                        dst = dst_dir / sub_enc
                        if dst.is_file() and abs(dst.stat().st_mtime - st.st_mtime) < 2:
                            continue
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(seal(key, src.read_bytes(), sub.as_posix()))
                        os.utime(dst, (st.st_atime, st.st_mtime))
                        copied += 1
                        continue
                    have.add(sub)
                    dst = dst_dir / sub
                    if dst.is_file() and dst.stat().st_size == st.st_size and dst.stat().st_mtime >= st.st_mtime - 2:
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    copied += 1
            if dst_dir.is_dir():
                for dst in dst_dir.rglob("*"):
                    if dst.is_file() and dst.relative_to(dst_dir) not in have:
                        dst.unlink()
                        removed += 1
        return copied, removed

    def prune(self) -> int:
        """Every day for keep_days, then the first of each month for good."""
        today = dt.date.fromisoformat(day_of(dt.datetime.fromtimestamp(self.clock())))
        months: set[str] = set()
        gone = 0
        for z in self.zips():                     # oldest first: the first one of a month is the keeper
            day = dt.date.fromisoformat(self.day_of_file(z))
            month = day.isoformat()[:7]
            first_of_month = month not in months
            months.add(month)
            if (today - day).days > self.keep_days and not first_of_month:
                z.unlink()
                gone += 1
        return gone

    def status(self) -> dict:
        z = self.zips()
        return {"folder": str(self.folder), "latest": self.latest(), "count": len(z),
                "mb": round(sum(p.stat().st_size for p in z) / 1e6, 1), "error": self.last_error,
                "encrypted": self.keys is not None,
                "code_pending": bool(self.keys is not None and self.keys.pending_code())}

    def spoken(self) -> str:
        s = self.status()
        if not s["latest"]:
            return "I haven't made a backup yet."
        when = "today" if s["latest"] == day_of(dt.datetime.fromtimestamp(self.clock())) else f"on {s['latest']}"
        return f"Last backup was {when}. I'm keeping {s['count']} of them ({s['mb']} MB) in {s['folder']}."

    # ----- every night -----
    def start(self, every_s: float = 1800) -> "Backup":
        def loop():
            self._stop.wait(120)                  # let start-up settle first
            while not self._stop.is_set():
                try:
                    if self.due():
                        self.run()
                except Exception as exc:
                    self.last_error = str(exc)
                    log.warning("backup failed: %s", exc)
                self._stop.wait(every_s)

        threading.Thread(target=loop, name="backup", daemon=True).start()
        return self

    def stop(self):
        self._stop.set()


def snapshot(src: Path, dst: Path):
    """A consistent copy of a live SQLite database."""
    a = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
    b = sqlite3.connect(dst)
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()


def restore(day: str, backup: Backup | None = None) -> list[str]:
    import io

    b = backup or Backup()
    z = b.folder / f"sanae-{day}.zip"
    enc = z.with_name(z.name + ".enc")
    key = None
    if enc.is_file():
        if b.keys is None:
            raise RuntimeError("that backup is encrypted: unlock it first (python -m sanae.backup unlock)")
        key = b.keys.key()
        data = io.BytesIO(unseal(key, enc.read_bytes(), z.name))
    elif z.is_file():
        data = z
    else:
        raise FileNotFoundError(f"no backup for {day} in {b.folder}")
    out = []
    with zipfile.ZipFile(data) as zf:
        for name in zf.namelist():
            dst = b.root / name
            if dst.exists():
                shutil.copy2(dst, dst.with_name(dst.name + ".before-restore"))
            dst.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(dst, "wb") as f:
                shutil.copyfileobj(src, f)
            out.append(name)
    for rel in b.folders:                         # photos / voice notes: copy back what's missing
        src_dir = b.folder / "files" / rel
        if src_dir.is_dir():
            for src in src_dir.rglob("*"):
                sub = src.relative_to(src_dir)
                sealed = src.name.endswith(".enc")
                if sealed:
                    sub = sub.with_name(sub.name[:-4])
                dst = b.root / rel / sub
                if not src.is_file() or dst.exists() or (sealed and key is None):
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                if sealed:
                    dst.write_bytes(unseal(key, src.read_bytes(), sub.as_posix()))
                else:
                    shutil.copy2(src, dst)
    return out


def make(cfg) -> Backup | None:
    c = cfg.get("backup", {}) or {}
    if c.get("enabled", True) is False:
        return None
    b = Backup(c.get("folder") or None, int(c.get("keep_days", KEEP_DAYS)))
    from . import credstore

    if c.get("encrypt", True) is not False and credstore.available():
        b.keys = BackupKeys(b.folder, credstore.WindowsStore())
    else:
        log.warning("backups are NOT encrypted (no Windows Credential Manager here, or backup.encrypt false)")
    return b


def show_code(b: Backup) -> int:
    """The recovery code, once, after a Windows Hello check, in a window screen capture can't see."""
    import asyncio
    import tkinter as tk

    from .vault import _no_capture

    code = b.keys.pending_code() if b.keys is not None else None
    if not code:
        print("No recovery code waiting to be shown (it was shown already).")
        return 1

    async def verify():
        from winrt.windows.security.credentials.ui import UserConsentVerificationResult, UserConsentVerifier

        res = await UserConsentVerifier.request_verification_async("Show Sanae's backup recovery code")
        return res == UserConsentVerificationResult.VERIFIED

    if not asyncio.run(verify()):
        return 1
    root = tk.Tk()
    root.title("Sanae backups")
    root.configure(bg="#0b1220")
    root.attributes("-topmost", True)
    w, h = 460, 230
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    root.update_idletasks()
    _no_capture(int(root.wm_frame(), 16))
    tk.Label(root, text="Backup recovery code", bg="#0b1220", fg="#22d3ee", font=("Segoe UI Semibold", 13)).pack(pady=(18, 6))
    tk.Label(root, text=code, bg="#0b1220", fg="#e6edf6", font=("Consolas", 14)).pack(pady=6)
    tk.Label(root, text="Your backups in OneDrive are encrypted. This code is the only way to open them on another "
                        "laptop or after a Windows reset. Write it down, off this laptop. It won't be shown again.",
             bg="#0b1220", fg="#8a97ab", font=("Segoe UI", 10), wraplength=420, justify="center").pack()

    def done():
        b.keys.code_seen()
        root.destroy()

    tk.Button(root, text="I wrote it down", command=done, bg="#14203a", fg="#e6edf6", relief="flat",
              padx=14, pady=4).pack(pady=12)
    root.mainloop()
    return 0


if __name__ == "__main__":
    from .config import load_config

    args = sys.argv[1:]
    b = make(load_config()) or Backup()
    if args[:1] == ["restore"] and len(args) == 2:
        print("restored:", ", ".join(restore(args[1], b)))
    elif args[:1] == ["list"]:
        for z in b.zips():
            print(z.name, f"{z.stat().st_size // 1024} KB")
    elif args[:1] == ["now"]:
        print(b.run())
    elif args[:1] == ["show-code"]:
        sys.exit(show_code(b))
    elif args[:1] == ["unlock"]:
        ok = b.keys is not None and b.keys.unlock(input("Backup recovery code: "))
        print("Unlocked: this laptop can make and restore encrypted backups." if ok else "That code doesn't open these backups.")
    else:
        print("usage: python -m sanae.backup list | now | restore YYYY-MM-DD | show-code | unlock")
