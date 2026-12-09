"""Code-job tests and builds run boxed in (sandbox.py)."""
import os
import sys
from pathlib import Path

import pytest

from sanae import sandbox


def test_the_environment_loses_anything_secret():
    env = sandbox.clean_env({"PATH": "x", "GITHUB_TOKEN": "t", "OPENAI_API_KEY": "k", "AWS_SECRET": "s",
                             "SANAE_PHONE_TOKEN": "p", "USERPROFILE": "C:/u", "RANDOM_THING": "r"}, temp=Path("C:/w/t"))
    assert env["PATH"] == "x" and env["USERPROFILE"] == "C:/u" and env["SANAE_LAB"] == "1"
    assert not any(k in env for k in ("GITHUB_TOKEN", "OPENAI_API_KEY", "AWS_SECRET", "SANAE_PHONE_TOKEN", "RANDOM_THING"))
    assert env["TEMP"] == env["TMP"] == str(Path("C:/w/t"))


def test_claude_gets_exact_boxed_commands():
    line = sandbox.shell_line(["C:\My Projects\py.exe", "C:\My Projects\sanae\sandbox.py", "--", "x", "-m", "pytest"])
    assert line == '"C:/My Projects/py.exe" "C:/My Projects/sanae/sandbox.py" -- x -m pytest'
    assert sandbox.blocked("Error: EPERM: operation not permitted, open 'node_modules/.cache'")
    from sanae.devloop import ALLOWED_TOOLS, PROJECT_TOOLS

    for tools in (ALLOWED_TOOLS, PROJECT_TOOLS):                 # no way to run code outside the box
        assert not any("pytest" in t or "npm" in t or "vitest" in t or "jest" in t for t in tools), tools


@pytest.mark.skipif(os.name != "nt" or os.environ.get("SANAE_SANDBOX"), reason="Windows Low integrity")
def test_boxed_code_writes_only_in_its_folder(tmp_path):
    pytest.importorskip("win32security")
    outside = Path(os.environ["USERPROFILE"]) / f"sanae-sandbox-test-{os.getpid()}.txt"
    box = tmp_path / "box"
    code = ("import os, pathlib\n"
            "pathlib.Path('inside.txt').write_text('ok')\n"
            f"try:\n    pathlib.Path(r'{outside}').write_text('escaped'); print('ESCAPED')\n"
            "except PermissionError: print('blocked')\n"
            "print('lab' if os.environ.get('SANAE_LAB') == '1' else 'no lab')\n")
    try:
        rc, out = sandbox.run([sys.executable, "-c", code], box, timeout=60)
        assert rc == 0 and "blocked" in out and "lab" in out and "ESCAPED" not in out
        assert (box / "inside.txt").read_text() == "ok" and not outside.exists()
    finally:
        outside.unlink(missing_ok=True)
