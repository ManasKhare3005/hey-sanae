"""Weekly security check: what the red-team round looked for, on a schedule.

Sunday evening (or the first quiet moment after, if the laptop was off), never during a game,
CPU only (no model):
  1. secrets kept by mistake: every text column of sanae.db and every log line through the
     secrets_guard patterns (only where and how many: values are never read out);
  2. reachable from outside: Sanae (8765), Ollama (11434) and SearXNG (8888) must listen on
     loopback only (Tailscale serve is the one way in);
  3. plain files: secrets still typed into secrets.yaml, a phone token file, unencrypted backups,
     the backup recovery code not yet written down, a vault phone link left waiting;
  4. the phone token's age (rotate after 180 days);
  5. known holes in the Python and dashboard packages (pip-audit / npm audit: these send package
     names and versions, nothing else, to PyPI / OSV / npm);
  6. the security tests (secrets, prompt injection, vault, uploads, tokens, backups).
The report goes to the dashboard's Privacy tab; the phone gets a notification only when something
needs a look. Run now: python -m sanae.securityscan
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import ROOT

log = logging.getLogger(__name__)
PORTS = {8765: "Sanae", 11434: "Ollama", 8888: "SearXNG"}
LOOPBACK = ("127.", "::1")
TOKEN_MAX_DAYS = 180
TESTS = ["tests/test_vault.py", "tests/test_credstore.py", "tests/test_backup.py",
         "tests/test_sanae.py::test_passwords_and_pins_never_stay_with_her",
         "tests/test_sanae.py::test_a_page_she_read_cant_make_her_send_things_out",
         "tests/test_sanae.py::test_find_files_skips_hidden_files"]
KV = "security:last"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


@dataclass
class Finding:
    level: str          # ok / warn / fail
    area: str
    text: str


def _run(cmd: list[str], cwd: Path, timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
                          creationflags=NO_WINDOW, encoding="utf-8", errors="replace")


# ---------- the checks (each returns findings; one failing never stops the rest) ----------

def stored_secrets(db: Path, logs: Path) -> list[Finding]:
    from .secrets_guard import redact

    hits: dict[str, int] = {}
    if db.is_file():
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for t in tables:
                cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")') if (r[2] or "").upper() in ("TEXT", "")]
                for c in cols:
                    for (v,) in con.execute(f'SELECT "{c}" FROM "{t}"'):
                        if isinstance(v, str) and v and redact(v) != v:
                            hits[f"{t}.{c}"] = hits.get(f"{t}.{c}", 0) + 1
        finally:
            con.close()
    for f in sorted(logs.glob("*.log*")) if logs.is_dir() else []:
        try:
            n = sum(1 for line in f.read_text(encoding="utf-8", errors="replace").splitlines() if redact(line) != line)
        except OSError:
            continue
        if n:
            hits[f"logs/{f.name}"] = n
    if not hits:
        return [Finding("ok", "Stored secrets", "No passwords, PINs or card numbers in her database or logs.")]
    where = ", ".join(f"{k} ({n})" for k, n in sorted(hits.items()))
    return [Finding("fail", "Stored secrets", f"Something that looks like a password or number is stored in: {where}. "
                    "Open the Privacy tab to look, or ask me to clean it.")]


def exposure(conns=None) -> list[Finding]:
    import psutil

    out = []
    try:
        conns = conns if conns is not None else psutil.net_connections(kind="inet")
    except Exception as exc:
        return [Finding("warn", "Network", f"Couldn't list open ports ({exc}).")]
    for c in conns:
        if c.status != "LISTEN" or not c.laddr or c.laddr.port not in PORTS:
            continue
        ip = c.laddr.ip
        if not ip.startswith(LOOPBACK):
            out.append(Finding("fail", "Network", f"{PORTS[c.laddr.port]} (port {c.laddr.port}) listens on {ip}: other "
                                                  "devices on the network can reach it. It should be 127.0.0.1 only."))
    return out or [Finding("ok", "Network", "Sanae, Ollama and SearXNG only listen on this laptop (loopback).")]


def plain_files(root: Path, backup=None, vault=None) -> list[Finding]:
    from . import credstore

    out = []
    secrets = root / "secrets.yaml"
    if secrets.is_file():
        import yaml

        try:
            data = yaml.safe_load(secrets.read_text(encoding="utf-8")) or {}
            plain = [p for p, v in credstore._leaves(data) if credstore.is_secret(p, v)]
        except Exception:
            plain = []
        if plain:
            out.append(Finding("warn", "Secrets file", f"secrets.yaml still has {len(plain)} value(s) in plain text "
                                                      f"({', '.join(plain)}): restart Sanae to move them."))
    if (root / "data" / "phone_token.txt").is_file():
        out.append(Finding("warn", "Secrets file", "The phone token is in a plain file (data/phone_token.txt)."))
    if backup is not None:
        s = backup.status()
        if not s.get("encrypted"):
            out.append(Finding("fail", "Backups", "Backups are NOT encrypted."))
        elif any(p.suffix == ".zip" for p in backup.zips()):
            out.append(Finding("warn", "Backups", "Some old backups are still plain zips (the next backup seals them)."))
        if s.get("code_pending"):
            out.append(Finding("warn", "Backups", "You haven't written down the backup recovery code yet "
                                                  "(Privacy tab, 'Show it once')."))
        if s.get("latest"):
            age = (dt.date.today() - dt.date.fromisoformat(s["latest"])).days
            if age > 3:
                out.append(Finding("warn", "Backups", f"The last backup is {age} days old."))
    if vault is not None:
        pending = (vault._load() or {}).get("pending_link")
        if pending:
            out.append(Finding("warn", "Vault", f"A phone link request from {pending.get('at', '?')[:10]} is still "
                                                 "waiting: if that wasn't you, cancel it."))
    return out or [Finding("ok", "Files", "No secrets in plain files; backups encrypted.")]


def token_age(store=None, now: dt.datetime | None = None) -> list[Finding]:
    from . import credstore

    if store is None:
        if not credstore.available():
            return []
        store = credstore.WindowsStore()
    written = getattr(store, "written", lambda n: None)(credstore.TOKEN_NAME)
    if written is None:
        return []
    days = ((now or dt.datetime.now()) - written).days
    if days > TOKEN_MAX_DAYS:
        return [Finding("warn", "Phone token", f"The phone token is {days} days old: make a new one (Privacy tab, "
                                               "Phone pairing) and pair again.")]
    return [Finding("ok", "Phone token", f"The phone token is {days} days old.")]


def dependencies(root: Path) -> list[Finding]:
    out = []
    try:
        r = _run([sys.executable, "-m", "pip_audit", "--format", "json", "--progress-spinner", "off"], root, 600)
        data = json.loads(r.stdout or "{}")
        vulns = [(d["name"], d["version"], v["id"]) for d in data.get("dependencies", []) for v in d.get("vulns", [])]
        if vulns:
            names = sorted({f"{n} {ver}" for n, ver, _ in vulns})
            out.append(Finding("warn", "Python packages", f"{len(vulns)} known issue(s) in: {', '.join(names)}. "
                                                         "Update them with pip install -U."))
        else:
            out.append(Finding("ok", "Python packages", "No known security issues in her Python packages."))
    except Exception as exc:
        out.append(Finding("warn", "Python packages", f"Couldn't check the Python packages ({str(exc)[:120]})."))
    npm = _npm()
    if npm and (root / "dashboard" / "package.json").is_file():
        try:
            r = _run([npm, "audit", "--omit=dev", "--json"], root / "dashboard", 300)
            meta = json.loads(r.stdout or "{}").get("metadata", {}).get("vulnerabilities", {})
            bad = {k: v for k, v in meta.items() if k in ("moderate", "high", "critical") and v}
            if bad:
                out.append(Finding("warn", "Dashboard packages", "npm audit: " + ", ".join(f"{v} {k}" for k, v in bad.items())
                                   + " (cd dashboard; npm audit fix)."))
            else:
                out.append(Finding("ok", "Dashboard packages", "No known issues in the dashboard's packages."))
        except Exception as exc:
            out.append(Finding("warn", "Dashboard packages", f"Couldn't run npm audit ({str(exc)[:120]})."))
    return out


def _npm() -> str | None:
    import shutil

    found = shutil.which("npm") or shutil.which("npm.cmd")
    if found:
        return found
    fnm = Path(os.environ.get("APPDATA", "")) / "fnm" / "aliases" / "default" / "npm.cmd"
    return str(fnm) if fnm.is_file() else None


def security_tests(root: Path) -> list[Finding]:
    try:
        r = _run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS], root, 600)
    except Exception as exc:
        return [Finding("warn", "Security tests", f"Couldn't run them ({str(exc)[:120]}).")]
    last = (r.stdout.strip().splitlines() or [""])[-1]
    if r.returncode == 0:
        return [Finding("ok", "Security tests", f"All passed ({re.sub(r' in [0-9.]+s.*', '', last).strip('= ')}).")]
    failed = [line.split("::")[-1].split(" ")[0] for line in r.stdout.splitlines() if line.startswith("FAILED")]
    return [Finding("fail", "Security tests", f"Failing: {', '.join(failed) or last}.")]


# ---------- running it ----------

class SecurityScan:
    def __init__(self, ctx=None, root: Path = ROOT, notify=None, clock=time.time):
        self.ctx, self.root, self.notify, self.clock = ctx, root, notify, clock
        self.running = False
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def _memory(self):
        return getattr(self.ctx, "memory", None)

    def last(self) -> dict | None:
        m = self._memory()
        raw = m.get(KV) if m is not None else None
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return None

    def run(self, deps: bool = True, tests: bool = True) -> dict:
        with self._lock:
            self.running = True
            try:
                findings: list[Finding] = []
                ctx = self.ctx
                checks = [lambda: stored_secrets(self.root / "data" / "sanae.db", self.root / "logs"),
                          exposure,
                          lambda: plain_files(self.root, getattr(ctx, "backup", None), getattr(ctx, "vault", None)),
                          token_age]
                if deps:
                    checks.append(lambda: dependencies(self.root))
                if tests:
                    checks.append(lambda: security_tests(self.root))
                for check in checks:
                    try:
                        findings += check()
                    except Exception as exc:
                        log.warning("security check failed: %s", exc)
                        findings.append(Finding("warn", "Check", f"One check didn't run ({str(exc)[:120]})."))
                report = {"at": dt.datetime.fromtimestamp(self.clock()).isoformat(timespec="minutes"),
                          "findings": [asdict(f) for f in findings],
                          "problems": sum(f.level != "ok" for f in findings)}
                previous = self.last()
                m = self._memory()
                if m is not None:
                    m.set(KV, json.dumps(report))
                folder = self.root / "data" / "security"
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{report['at'][:10]}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
                self._tell(report, previous)
                log.info("security check: %d finding(s) need a look", report["problems"])
                return report
            finally:
                self.running = False

    def _tell(self, report: dict, previous: dict | None):
        bad = [f for f in report["findings"] if f["level"] != "ok"]
        if not bad or self.notify is None:
            return
        old = {f["text"] for f in (previous or {}).get("findings", []) if f["level"] != "ok"}
        if all(f["text"] in old for f in bad) and not any(f["level"] == "fail" for f in bad):
            return                                     # the same warnings as last week: no new ping
        n = len(bad)
        self.notify(f"Weekly security check: {n} thing{'s' if n != 1 else ''} to look at "
                    f"({bad[0]['area'].lower()}{' and more' if n > 1 else ''}). It's in the dashboard's Privacy tab.")

    def due(self) -> bool:
        now = dt.datetime.fromtimestamp(self.clock())
        last = self.last()
        if last:
            age = now - dt.datetime.fromisoformat(last["at"])
            if age < dt.timedelta(days=6):
                return False
            if age >= dt.timedelta(days=8):
                return True                            # missed its Sunday (laptop off): the first chance
        return now.weekday() == 6 and now.hour >= 20

    def start(self, every_s: float = 1800, blocked=lambda: False) -> "SecurityScan":
        def loop():
            self._stop.wait(600)
            while not self._stop.is_set():
                try:
                    if self.due() and not blocked():
                        self.run()
                except Exception as exc:
                    log.warning("weekly security check failed: %s", exc)
                self._stop.wait(every_s)

        threading.Thread(target=loop, name="security-scan", daemon=True).start()
        return self

    def stop(self):
        self._stop.set()

    def spoken(self) -> str:
        last = self.last()
        if not last:
            return "I haven't run a security check yet. Say 'run a security check' and I'll do one now."
        bad = [f for f in last["findings"] if f["level"] != "ok"]
        when = last["at"][:10]
        if not bad:
            return f"My last security check, on {when}, found nothing to worry about."
        return f"My last security check, on {when}, found {len(bad)} thing(s): " + " ".join(f["text"] for f in bad[:2])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    rep = SecurityScan().run()
    for f in rep["findings"]:
        print(f"[{f['level']:4}] {f['area']}: {f['text']}")
