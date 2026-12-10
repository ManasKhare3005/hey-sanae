"""She calls you (calls.py): planning a call, ringing once, missed and declined calls stay quiet."""
import datetime as dt

from sanae.agent import part_route
from sanae.calls import CALL_ME, PlannedCalls, you_form

T0 = dt.datetime(2026, 12, 9, 18, 0)


def make():
    t = {"now": T0.timestamp()}
    return PlannedCalls(clock=lambda: t["now"]), t


def test_what_counts_as_call_me():
    c, _ = make()
    assert c.route("call me at 8:30") == ("call_me", {"when": "at 8:30", "why": ""})
    assert c.route("can you call me in 20 minutes to check on the laundry?") == \
        ("call_me", {"when": "in 20 minutes", "why": "check on the laundry"})
    assert c.route("call me tomorrow at 7 am so I wake up") == ("call_me", {"when": "tomorrow at 7 am", "why": "I wake up"})
    assert c.route("don't call me") == ("cancel_call", {})
    for s in ["call me Manas", "call me crazy but I like it", "call me maybe", "you can call me by my nickname",
              "call mom at 5"]:
        assert c.route(s) is None and not CALL_ME.search(s), s


def test_plan_ring_and_miss_once():
    c, t = make()
    assert c.plan("in 20 minutes", "wake me up") == "Okay! I'll call you today at 6:20 PM to wake you up."
    assert c.spoken() == "I'll call you today at 6:20 PM to wake you up."
    assert c.tick() == []
    t["now"] += 20 * 60
    (kind, data), = c.tick()
    assert kind == "ring" and data["action"] == "ring" and data["why"] == "wake you up"
    assert c.tick() == []                                    # rings once, not every tick
    t["now"] += 46
    assert c.tick() == [("ring", {"action": "missed", "id": data["id"]})]
    t["now"] += 3600
    assert c.tick() == [] and c.planned() == []              # no second try


def test_answer_and_decline():
    c, t = make()
    c.plan("in 5 minutes")
    t["now"] += 300
    (_, ring), = c.tick()
    picked = c.answered(ring["id"])
    assert picked is not None and c.opener(picked) == "[happy] Hey, it's me! You asked me to call. What's up?"
    assert c.answered(ring["id"]) is None                     # only a ringing call can be picked up
    c.plan("in 5 minutes", "talk about the trip")
    t["now"] += 300
    (_, ring2), = c.tick()
    assert c.declined(ring2["id"]) is not None
    t["now"] += 60
    assert c.tick() == []                                     # declined: no "missed" either


def test_odd_times_and_cancel():
    c, t = make()
    assert c.plan("whenever").startswith("When should I call?")
    assert c.plan("at 9 am today").startswith("That's already passed")
    c.plan("at 9 pm")
    assert c.cancel() == "Okay, I won't call." and c.cancel() == "I didn't have a call planned."
    c.plan("in 2 minutes")
    t["now"] += 3600                                           # the laptop was off at the time
    assert c.tick() == [] and c.all()[-1]["state"] == "skipped"


def test_you_form_and_routing_to_the_tool():
    assert you_form("remind me about my exam") == "remind you about your exam"
    from types import SimpleNamespace

    c, _ = make()
    reg = SimpleNamespace(context=SimpleNamespace(parts=[c]), tools={"call_me": 1, "cancel_call": 1})
    assert part_route("call me at 9 pm", reg) == ("call_me", {"when": "at 9 pm", "why": ""})


def test_the_live_call_opens_with_why_and_decline_endpoint(monkeypatch):
    from types import SimpleNamespace

    import numpy as np

    import sanae.tts as tts
    from test_sanae import api_client

    monkeypatch.setattr(tts, "make_voice", lambda cfg: SimpleNamespace(
        synthesize=lambda text: (np.zeros(2205, np.float32), 22050)))
    client, rt = api_client()
    c, t = make()
    rt.ctx.calls = c
    said = []
    rt.ctx.agent = SimpleNamespace(add_said=lambda line, why="": said.append((line, why)), persona=None, calm=None)
    c.plan("in 1 minute", "check on the laundry")
    t["now"] += 60
    (_, ring), = c.tick()
    with client.websocket_connect(f"/api/call/live?ring={ring['id']}", headers={"host": "127.0.0.1:8765"}) as ws:
        first = ws.receive_json()
        while first["type"] != "say":
            first = ws.receive_json()
        assert first["text"] == "Hey, it's me! You asked me to call you to check on the laundry."
        ws.send_json({"type": "bye"})
    assert "asked you to" in said[0][1]
    c.plan("in 1 minute")
    t["now"] += 60
    (_, ring), = c.tick()
    assert client.post(f"/api/call/ring/{ring['id']}/decline", headers={"host": "127.0.0.1:8765"}).json() == {"ok": True}
    assert client.post(f"/api/call/ring/{ring['id']}/decline", headers={"host": "127.0.0.1:8765"}).status_code == 404
