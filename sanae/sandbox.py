"""Run code-job tests and builds boxed in: Windows Low integrity, a cleaned environment, a time limit.

Claude Code writes the change; running the project's tests or build runs code it just wrote. Here
that code runs as a Low integrity process (like a browser's sandboxed tabs): it can read, but it can
only WRITE inside folders marked Low (the job's worktree and its own temp folder), so not your
files, Sanae's data/ or settings, the registry's user keys, or other programs' windows.
Variables that look like secrets are dropped from its environment, SANAE_LAB=1 keeps Sanae's code
away from the real database and Credential Manager, and it's killed after the time limit
(with everything it started, via a job object).

    python -m sanae.sandbox -- <command...>      (what Claude runs in a code job: see devloop.py)
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

SECRETISH = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|ACCESS_?KEY|PRIVATE|CREDENTIAL|AUTH|COOKIE|SESSION)", re.I)
KEEP = {"PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "OS", "USERNAME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
        "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES",
        "PROGRAMW6432", "PUBLIC", "ALLUSERSPROFILE", "LANG", "PYTHONIOENCODING", "PYTHONUTF8", "NODE_OPTIONS",
        "FNM_DIR", "FNM_MULTISHELL_PATH", "JAVA_HOME", "ANDROID_HOME", "SANAE_DEV_JOB", "CI"}
LOW_SID = "S-1-16-4096"


def clean_env(env: dict | None = None, temp: Path | None = None) -> dict:
    env = dict(os.environ if env is None else env)
    out = {k: v for k, v in env.items() if k.upper() in KEEP and not SECRETISH.search(k)}
    out.update({"SANAE_LAB": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "SANAE_SANDBOX": "1"})
    if temp is not None:
        out["TEMP"] = out["TMP"] = str(temp)
    return out


def mark_low(folder: Path) -> bool:
    """Let Low integrity processes write in this folder (and everything made in it)."""
    folder.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(["icacls", str(folder), "/setintegritylevel", "(OI)(CI)L", "/q"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.returncode == 0


def _low_token():
    import win32security as ws

    import win32api

    me = ws.OpenProcessToken(win32api.GetCurrentProcess(), ws.TOKEN_DUPLICATE | ws.TOKEN_QUERY |
                             ws.TOKEN_ADJUST_DEFAULT | ws.TOKEN_ASSIGN_PRIMARY)
    tok = ws.DuplicateTokenEx(me, ws.SecurityImpersonation, ws.TOKEN_ALL_ACCESS, ws.TokenPrimary)
    sid = ws.ConvertStringSidToSid(LOW_SID)
    ws.SetTokenInformation(tok, ws.TokenIntegrityLevel, (sid, ws.SE_GROUP_INTEGRITY))
    return tok


def run(cmd: list[str], cwd: Path, timeout: float = 900, writable: list[Path] | None = None) -> tuple[int, str]:
    """Run `cmd` at Low integrity in `cwd`; returns (exit code, output). Falls back to an ordinary
    (but still cleaned) process off Windows."""
    cwd = Path(cwd)
    temp = cwd / ".sandbox-tmp"
    for folder in [cwd, temp, *(writable or [])]:
        mark_low(folder) if os.name == "nt" else folder.mkdir(parents=True, exist_ok=True)
    env = clean_env(temp=temp)
    if os.name != "nt":
        p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    import win32api
    import win32con
    import win32event
    import win32file
    import win32job
    import win32pipe
    import win32process
    import win32security as ws

    sa = ws.SECURITY_ATTRIBUTES()
    sa.bInheritHandle = True
    read, write = win32pipe.CreatePipe(sa, 0)
    win32api.SetHandleInformation(read, win32con.HANDLE_FLAG_INHERIT, 0)
    si = win32process.STARTUPINFO()
    si.dwFlags = win32con.STARTF_USESTDHANDLES | win32con.STARTF_USESHOWWINDOW
    si.wShowWindow = win32con.SW_HIDE
    si.hStdOutput = si.hStdError = write
    si.hStdInput = None
    job = win32job.CreateJobObject(None, "")
    info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
    line = subprocess.list2cmdline(cmd)
    hp, ht, pid, tid = win32process.CreateProcessAsUser(
        _low_token(), None, line, None, None, True,
        win32con.CREATE_SUSPENDED | win32con.CREATE_NO_WINDOW | win32con.CREATE_UNICODE_ENVIRONMENT,
        env, str(cwd), si)
    win32job.AssignProcessToJobObject(job, hp)
    win32process.ResumeThread(ht)
    win32file.CloseHandle(write)
    chunks: list[bytes] = []

    import threading

    def pump():
        while True:
            try:
                _, data = win32file.ReadFile(read, 65536)
            except Exception:
                break
            if not data:
                break
            chunks.append(data)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    done = win32event.WaitForSingleObject(hp, int(timeout * 1000))
    if done != win32event.WAIT_OBJECT_0:
        win32job.TerminateJobObject(job, 1)
        code = -1
        chunks.append(f"\n[sandbox] stopped after {int(timeout)} s\n".encode())
    else:
        code = win32process.GetExitCodeProcess(hp)
    reader.join(5)
    win32job.TerminateJobObject(job, 0)          # anything it left running
    for h in (hp, ht, read, job):
        try:
            win32file.CloseHandle(h)
        except Exception:
            pass
    return code, b"".join(chunks).decode("utf-8", errors="replace")


def boxed(cmd: list[str]) -> list[str]:
    """`cmd` run through this file as a script (so it works from any project's folder)."""
    root = Path(__file__).resolve().parent.parent
    py = root / ".venv" / "Scripts" / "python.exe"
    return [str(py if py.exists() else Path(sys.executable)), str(Path(__file__).resolve()), "--", *cmd]


def shell_line(cmd: list[str]) -> str:
    """How Claude's Bash tool types it: forward slashes, quotes around paths with spaces."""
    def q(a: str) -> str:
        a = a.replace("\\", "/") if (":" in a[:3] or a.startswith((".", "/"))) else a
        return f'"{a}"' if " " in a else a
    return " ".join(q(a) for a in cmd)


DENIED = ("EPERM", "EACCES", "Access is denied", "PermissionError", "operation not permitted")


def blocked(out: str) -> bool:
    """The run failed because it tried to write outside its folder (not a real test failure)."""
    return any(d in out for d in DENIED)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--":
        args = args[1:]
    if not args:
        print("usage: python -m sanae.sandbox -- <command...>")
        return 2
    code, out = run(args, Path.cwd(), timeout=float(os.environ.get("SANAE_SANDBOX_TIMEOUT", 900)))
    sys.stdout.write(out)
    return code if code >= 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
