import datetime as dt
import sqlite3
from types import SimpleNamespace as NS

from sanae import securityscan as S


def test_finds_secrets_kept_by_mistake_without_reading_them_out(tmp_path):
    db = tmp_path / "sanae.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE turns (user TEXT, reply TEXT, n INTEGER)")
    con.execute("INSERT INTO turns VALUES ('my bank pin is 8812', 'ok', 1)")
    con.execute("INSERT INTO turns VALUES ('skipping breakfast again', 'hm', 2)")
    con.commit()
    con.close()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "sanae.log").write_text("heard: what's the weather\nheard: wifi password is hunter2zz\n", encoding="utf-8")
    [f] = S.stored_secrets(db, logs)
    assert f.level == "fail" and "turns.user (1)" in f.text and "logs/sanae.log (1)" in f.text
    assert "8812" not in f.text and "hunter2zz" not in f.text
    assert S.stored_secrets(tmp_path / "none.db", tmp_path / "nologs")[0].level == "ok"


def test_ports_must_stay_on_loopback():
    c = lambda ip, port, st="LISTEN": NS(status=st, laddr=NS(ip=ip, port=port))   # noqa: E731
    assert S.exposure([c("127.0.0.1", 8765), c("127.0.0.1", 11434), c("0.0.0.0", 445)])[0].level == "ok"
    bad = S.exposure([c("0.0.0.0", 11434), c("192.168.1.5", 8765), c("0.0.0.0", 8888, "ESTABLISHED")])
    assert [f.level for f in bad] == ["fail", "fail"] and "Ollama" in bad[0].text and "Sanae" in bad[1].text


def test_plain_files_backups_and_token_age(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "secrets.yaml").write_text('email:\n  app_password: "abcd efgh ijkl mnop"\n  to: "@windows-credentials"\n', encoding="utf-8")
    (tmp_path / "data" / "phone_token.txt").write_text("x" * 43)
    backup = NS(status=lambda: {"encrypted": False, "latest": dt.date.today().isoformat(), "code_pending": False},
                zips=lambda: [])
    texts = " | ".join(f.text for f in S.plain_files(tmp_path, backup))
    assert "email.app_password" in texts and "abcd" not in texts and "phone token" in texts and "NOT encrypted" in texts
    store = NS(written=lambda n: dt.datetime(2026, 1, 1))
    assert S.token_age(store, dt.datetime(2026, 12, 8))[0].level == "warn"
    assert S.token_age(store, dt.datetime(2026, 2, 1))[0].level == "ok"


def test_weekly_timing_and_only_new_problems_ping_the_phone():
    kv, sent = {}, []
    t = {"now": dt.datetime(2026, 12, 13, 21).timestamp()}                      # Sunday 9 PM
    scan = S.SecurityScan(NS(memory=NS(get=kv.get, set=kv.__setitem__)), notify=sent.append, clock=lambda: t["now"])
    assert scan.due()
    warn = {"level": "warn", "area": "Backups", "text": "old"}
    kv[S.KV] = '{"at": "2026-12-13T21:00", "findings": [], "problems": 0}'
    assert not scan.due()
    t["now"] = dt.datetime(2026, 12, 22, 10).timestamp()                        # missed a Sunday: catch up
    assert scan.due()
    scan._tell({"findings": [warn]}, None)
    scan._tell({"findings": [warn]}, {"findings": [warn]})                       # same warning again: quiet
    scan._tell({"findings": [{**warn, "level": "fail"}]}, {"findings": [warn]})
    assert len(sent) == 2 and "Privacy tab" in sent[0]


def test_dashboard_pages_are_not_cached():
    from sanae.server import DIST
    from tests.test_sanae import api_client

    if not (DIST / "index.html").exists():
        return
    client, _ = api_client()
    r = client.get("/")
    assert r.status_code == 200 and r.headers.get("cache-control") == "no-cache"
