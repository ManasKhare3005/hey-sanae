"""Secrets Sanae needs at start-up (Gmail app passwords, the Canvas feed link, the phone token) are
kept in Windows Credential Manager instead of plain text files.

Credential Manager encrypts them with your Windows login (DPAPI), so a copy of the project
folder, a backup, a OneDrive sync, an accidental `git add`, or a screenshot of secrets.yaml (it
happened once) shows only "@windows-credentials". Anything running as you while you're logged in
can still read them; that's the trade-off for Sanae starting on her own without asking for
your face.

  - At start-up, migrate(): every secret-looking value still in secrets.yaml (password, token,
    secret, key, the ics feed link) is moved into Credential Manager as "Sanae/<dotted.path>" and
    replaced in the file by @windows-credentials (comments and everything else stay). Placeholder
    values ("xxxx xxxx xxxx xxxx") stay in the file so you can see what still needs filling in.
  - load_config() resolves @windows-credentials back into the values, in memory only.
  - Paste a new password into secrets.yaml any time: it's moved on the next start.
  - Undo: python -m sanae.credstore restore   (writes the values back into secrets.yaml)
          python -m sanae.credstore list      (names only)
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path

log = logging.getLogger(__name__)
MARK = "@windows-credentials"
PREFIX = "Sanae/"
SECRET_KEY = re.compile(r"(password|passwd|token|secret|api_?key|ics_url|feed_url)$", re.I)
PLACEHOLDER = re.compile(r"^(?:[xX\s*_-]+|paste.*|your .*|change.?me|todo|<.*>)$", re.I)


class WindowsStore:
    """Generic credentials, stored for this machine only (not roamed to other PCs)."""

    def get(self, name: str) -> str | None:
        import pywintypes
        import win32cred

        try:
            cred = win32cred.CredRead(PREFIX + name, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error:
            return None
        blob = cred.get("CredentialBlob") or b""
        return blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)

    def put(self, name: str, value: str):
        import win32cred

        win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": PREFIX + name,
                             "UserName": "sanae", "CredentialBlob": value,
                             "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                             "Comment": "Sanae start-up secret (python -m sanae.credstore)"}, 0)

    def written(self, name: str):
        """When it was last saved (local time), or None."""
        import datetime as dt

        import pywintypes
        import win32cred

        try:
            cred = win32cred.CredRead(PREFIX + name, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error:
            return None
        when = cred.get("LastWritten")
        return dt.datetime.fromtimestamp(when.timestamp()) if when is not None else None

    def delete(self, name: str):
        import pywintypes
        import win32cred

        try:
            win32cred.CredDelete(PREFIX + name, win32cred.CRED_TYPE_GENERIC, 0)
        except pywintypes.error:
            pass

    def names(self) -> list[str]:
        import pywintypes
        import win32cred

        try:
            creds = win32cred.CredEnumerate(PREFIX + "*", 0) or []
        except pywintypes.error:
            return []
        return sorted(c["TargetName"][len(PREFIX):] for c in creds)


def available() -> bool:
    if os.name != "nt" or os.environ.get("SANAE_LAB"):
        return False
    try:
        import win32cred  # noqa: F401
    except ImportError:
        return False
    return True


def _leaves(data, path=""):
    if isinstance(data, dict):
        for k, v in data.items():
            yield from _leaves(v, f"{path}.{k}" if path else str(k))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from _leaves(v, f"{path}.{i}")
    else:
        yield path, data


def is_secret(path: str, value) -> bool:
    return (isinstance(value, str) and bool(value.strip()) and SECRET_KEY.search(path.rsplit(".", 1)[-1]) is not None
            and value != MARK and not PLACEHOLDER.match(value.strip()))


def resolve(data, store, path: str = ""):
    """A copy of `data` with every @windows-credentials swapped for the stored value."""
    if isinstance(data, dict):
        return {k: resolve(v, store, f"{path}.{k}" if path else str(k)) for k, v in data.items()}
    if isinstance(data, list):
        return [resolve(v, store, f"{path}.{i}") for i, v in enumerate(data)]
    if data == MARK:
        value = store.get(path)
        if value is None:
            log.warning("secrets.yaml: %s is in Credential Manager but missing there; paste it again", path)
            return ""
        return value
    return data


def migrate(file: Path, store) -> list[str]:
    """Move secret values out of the file. Returns the names moved. The file is only replaced once
    reading it back gives exactly the same values."""
    import yaml

    text = file.read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    moving = [(p, v) for p, v in _leaves(data) if is_secret(p, v)]
    if not moving:
        return []
    lines = text.splitlines(keepends=True)
    replaced, cursor = [], 0
    for path, value in moving:                     # in file order (YAML keeps it), so a repeated value is fine
        key = path.rsplit(".", 1)[-1]
        hit = next((i for i in range(cursor, len(lines))
                    if re.match(rf"\s*(?:-\s*)?{re.escape(key)}\s*:", lines[i]) and value in lines[i]), None)
        if hit is None:
            log.warning("secrets.yaml: couldn't find %s; left it in the file", path)
            continue
        line, at = lines[hit], lines[hit].index(value)
        quoted = at > 0 and line[at - 1] in "\"'"
        lines[hit] = line[:at] + (MARK if quoted else f'"{MARK}"') + line[at + len(value):]
        cursor = hit + 1
        replaced.append((path, value))
    if not replaced:
        return []
    for path, value in replaced:
        store.put(path, value)
    new_text = "".join(lines)
    if resolve(yaml.safe_load(new_text) or {}, store) != resolve(data, store):
        log.warning("secrets.yaml: the rewritten file didn't read back the same; left it as it was")
        return []
    tmp = file.with_suffix(".yaml.tmp")
    tmp.write_text(new_text, encoding="utf-8")
    os.replace(tmp, file)
    return [p for p, _ in replaced]


def _get(data, path: str):
    for part in path.split("."):
        if isinstance(data, list):
            data = data[int(part)]
        elif isinstance(data, dict):
            data = data.get(part)
        else:
            return None
    return data


def restore(file: Path, store) -> int:
    """Put the values back into secrets.yaml (undo)."""
    import yaml

    text = file.read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    lines, n = text.splitlines(keepends=True), 0
    for path, value in _leaves(data):
        if value != MARK:
            continue
        real = store.get(path)
        key = path.rsplit(".", 1)[-1]
        for i, line in enumerate(lines):
            if real is not None and re.match(rf"\s*(?:-\s*)?{re.escape(key)}\s*:", line) and MARK in line:
                lines[i] = line.replace(MARK, real.replace('"', '\\"'), 1)
                n += 1
                break
    file.write_text("".join(lines), encoding="utf-8")
    return n


# ---------- the phone token ----------

TOKEN_NAME = "phone_token"


def phone_token(file: Path, store, make) -> str:
    """The phone token from Credential Manager; an old data/phone_token.txt is moved in (and deleted)."""
    token = store.get(TOKEN_NAME)
    if file.exists():
        old = file.read_text(encoding="utf-8").strip()
        if not token and len(old) >= 24:
            token = old
            store.put(TOKEN_NAME, token)
        if store.get(TOKEN_NAME) == token:
            file.unlink()
    if not token or len(token) < 24:
        token = make()
        store.put(TOKEN_NAME, token)
    return token


if __name__ == "__main__":
    import sys

    from .config import ROOT

    s, f = WindowsStore(), ROOT / "secrets.yaml"
    cmd = sys.argv[1:2] or ["list"]
    if cmd == ["restore"]:
        print(f"Put {restore(f, s)} value(s) back into secrets.yaml.")
    elif cmd == ["migrate"]:
        print("Moved:", ", ".join(migrate(f, s)) or "nothing")
    else:
        print("\n".join(s.names()) or "(none)")
