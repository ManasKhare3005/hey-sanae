"""Make the README images in docs/images. Never touches the real screen or the real database.

    .\\.venv\\Scripts\\python scripts\\readme_shots.py

The dashboard is the real API and the real page in a headless browser, on a temp database filled with
made-up demo data. No language model is called. Avatar images are headless renders of the built page
(the VRM has to exist: dashboard/dist/avatar/sanae.vrm); phone and watch images are the app tests'
snapshots from android/.
"""
from __future__ import annotations

import datetime as dt
import functools
import http.server
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["SANAE_LAB"] = "1"                 # the real database is refused from here on
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from sanae.config import load_config  # noqa: E402
from sanae.events import ApprovalBroker, EventBus  # noqa: E402
from sanae.main import build, static_info  # noqa: E402
from sanae.server import Runtime, serve  # noqa: E402

OUT = ROOT / "docs" / "images"
DIST = ROOT / "dashboard" / "dist"
PORT = 8791
PHONE = ROOT / "android/app/src/test/snapshots/images/com.manaskhare.sanae_"
WATCH = ROOT / "android/wear/src/test/snapshots/images/com.manaskhare.sanae.watch_ScreensTest_"


def seed(ctx, store):
    now = dt.datetime.now().replace(second=0, microsecond=0)
    chat = [
        ("What's on my plate tomorrow?", "Study group at 2, CS 105 at 4:30, and Lab 4 is due at 11:59 tonight. Busy, but not scary.", ["list_events", "canvas_due"]),
        ("Remind me to call mom at 6", "Done, I'll remind you at 6:00 PM. Tell her hi from me.", ["set_reminder"]),
        ("Ugh, that lab took forever", "Three hours on joins would wear anyone down. Want ideas for tomorrow, or do you just need to vent?", []),
        ("Just vent I guess", "I'm listening. What was the worst part?", []),
    ]
    for user, reply, tools in chat:
        store.log_turn(user, reply, tools)
    for fact in ("Alex's sister is called Maya", "The bike lock code is in the notes app", "Alex prefers morning classes"):
        store.add_fact(fact)
    for text, kind in (("Loves lofi playlists while coding", "like"), ("Maya is Alex's sister and lives in Austin", "person"),
                       ("Working on a Spark data pipeline for CS 105", "project"), ("Goes climbing on Saturdays", "routine")):
        ctx.friend.add(text, kind)
    ctx.friend.add_thread("the CS 105 midterm", now + dt.timedelta(days=3))
    ctx.reminders.add("Call mom", now + dt.timedelta(hours=2))
    ctx.reminders.add("Pay the insurance", now + dt.timedelta(days=4), repeat="monthly:5")
    ctx.todos.add("Laundry")
    ctx.todos.add("Buy eggs")
    today = dt.date.today()
    entries = [
        (1, "Alex finally got the Spark joins working after three hours and was too tired to celebrate. They called Maya on the walk home, and that helped.", "a bit tired", "tired"),
        (2, "Climbing in the morning, then a slow afternoon with the networks reading. Alex laughed at the pasta story again.", "upbeat", "great"),
        (3, "Midterm prep all day. Alex was stressed around lunch, took a walk, and came back calmer.", "steady", "stressed"),
    ]
    with store.lock:
        for back, text, tone, mood in entries:
            day = (today - dt.timedelta(days=back)).isoformat()
            store.db.execute("INSERT INTO diary (day, text, tone, created, updated, mood) VALUES (?,?,?,?,?,?)",
                             (day, text, tone, day, day, mood))
        store.db.commit()
    yesterday = (today - dt.timedelta(days=1)).isoformat()
    ctx.diary.add_moment("joke", "the pasta disaster", yesterday)
    ctx.diary.add_moment("nickname", "Professor Byte", yesterday)
    ctx.diary.add_moment("date", "Maya's birthday", yesterday, (today + dt.timedelta(days=20)).isoformat())


def dashboard():
    cfg = load_config()
    tmp = Path(tempfile.mkdtemp(prefix="sanae-shots-"))
    cfg["assistant"] = {**dict(cfg.assistant), "user_name": "Alex"}
    cfg["memory"] = {"enabled": True, "db": str(tmp / "memory.db")}
    cfg["course"] = {"folders": [str(tmp / "course")], "include_lecture_notes": False, "index": str(tmp / "course.db")}
    cfg["notes"] = {"folder": str(tmp / "notes"), "file": str(tmp / "quick.md")}
    cfg["secrets"] = {}
    cfg["projects"] = {"folders": []}
    cfg["brain"] = {"cloud": False, "chat": False}
    cfg["phone"] = {"enabled": False}
    bus = EventBus()
    approvals = ApprovalBroker(bus)
    ctx, _llm, _agent = build(cfg, lambda prompt: False, lambda *a: None, bus=bus, approvals=approvals)
    store = ctx.memory
    from sanae.diary import Diary
    from sanae.friend import FriendMemory
    ctx.friend, ctx.diary = FriendMemory(store), Diary(store)
    seed(ctx, store)
    info = static_info(cfg, "Hey Sanae", "voice")
    server = serve(Runtime(ctx, bus, approvals, lambda text, source="dashboard": "", info), "127.0.0.1", PORT)
    time.sleep(2)
    bus.publish("stage", {"stage": "idle"})
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1500, "height": 900}, device_scale_factor=1)
        page.goto(f"http://127.0.0.1:{PORT}/")
        page.wait_for_timeout(4000)
        bus.publish("wake", {})
        bus.publish("heard", {"text": "Remind me to call mom at 6"})
        bus.publish("tool_call", {"tool": "set_reminder", "args": {"text": "Call mom", "when": "6 PM"}})
        bus.publish("tool_result", {"tool": "set_reminder", "result": "Okay, I'll remind you at 6:00 PM."})
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / "dashboard.png"))
        page.locator(".bar-btn").filter(has_text="accuracy").click()      # opens the drawer
        page.wait_for_timeout(600)
        for label, name in (("About you", "dashboard-about"), ("Diary", "dashboard-diary")):
            page.locator(".drawer .tabs button").filter(has_text=label).click()
            page.wait_for_timeout(1500)
            page.screenshot(path=str(OUT / f"{name}.png"))
        browser.close()
    server.should_exit = True


def avatar():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DIST))
    handler.log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    hello = json.dumps({"id": 1, "ts": 0, "kind": "hello", "data": {"state": {"stage": {"stage": "idle"}}, "recent": []}})
    looks = {"hero": "2027-04-10T15:00", "halloween": "2026-10-31T20:00", "christmas": "2026-12-24T20:00",
             "spring": "2027-04-10T15:00", "autumn": "2026-09-20T15:00", "late_night": "2026-09-20T23:30"}
    shots = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 400, "height": 420}, device_scale_factor=2)
        page.route_web_socket("**/api/ws**", lambda ws: ws.send(hello))
        page.goto(f"http://127.0.0.1:{server.server_address[1]}/avatar.html?standalone=1&cursor=0"
                  "&frame=upper&scale=1&bubble=0&model=avatar%2Fsanae.vrm")
        page.wait_for_function("() => window.sanaeAvatar && window.sanaeAvatar.state().loaded", timeout=90000)
        page.wait_for_timeout(2000)
        for name, when in looks.items():
            page.evaluate(f"() => window.sanaeAvatar.season('{when}')")
            page.evaluate("() => window.sanaeAvatar.look(0, 0)")
            page.wait_for_timeout(2500)
            page.evaluate("() => window.sanaeAvatar.morph('EYE_Close', 0)")
            page.wait_for_timeout(150)
            path = OUT / f"_{name}.png"
            page.screenshot(path=str(path), omit_background=True)
            shots[name] = path
            page.evaluate("() => window.sanaeAvatar.morph(null)")
        browser.close()
    server.shutdown()
    hero = Image.open(shots["hero"]).convert("RGBA")
    hero.crop(hero.getbbox()).save(OUT / "sanae.png", optimize=True)
    strip([shots[k] for k in ("halloween", "christmas", "spring", "autumn", "late_night")], OUT / "seasons.png", 300)
    for path in shots.values():
        path.unlink()


def strip(paths: list, out: Path, height: int, gap: int = 16, background=None):
    images = [Image.open(p).convert("RGBA") for p in paths]
    images = [im.resize((round(im.width * height / im.height), height), Image.LANCZOS) for im in images]
    sheet = Image.new("RGBA", (sum(i.width for i in images) + gap * (len(images) - 1), height), background or (0, 0, 0, 0))
    x = 0
    for im in images:
        sheet.paste(im, (x, 0), im)
        x += im.width + gap
    sheet.save(out, optimize=True)


def apps():
    strip([f"{PHONE}{n}.png" for n in ("ScreensTest_sanae_chat", "ScreensTest_today_screen", "UsScreensTest_us_home",
                                       "UsScreensTest_notebook", "UsScreensTest_cooking")], OUT / "phone.png", 760)
    strip([f"{WATCH}{n}.png" for n in ("idle", "listening", "answered", "approval")], OUT / "watch.png", 280)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    apps() if "--dash" not in sys.argv else None
    avatar() if "--dash" not in sys.argv else None
    dashboard()
    print("saved to", OUT)
