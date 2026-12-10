"""Live calls (livecall.py): turn-taking from a PCM stream, sentence-by-sentence replies, talking over her."""
import json

import numpy as np

from sanae import remote
from sanae.call import ENDS
from sanae.livecall import CHUNK, RATE, Endpointer, LiveCall, wav_seconds


def tone(seconds, amp=6000, f=220):
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.int16).tobytes()


def hush(seconds, amp=60):
    rng = np.random.default_rng(1)
    return (rng.normal(0, amp, int(seconds * RATE))).astype(np.int16).tobytes()


def feed(ep, pcm, step=1600):
    out = []
    for i in range(0, len(pcm), step * 2):
        out += ep.feed(pcm[i:i + step * 2])
    return out


def test_a_turn_starts_and_ends_at_the_pause():
    ep = Endpointer()
    ev = feed(ep, hush(1.0) + tone(1.2) + hush(1.0))
    kinds = [e[0] for e in ev]
    assert kinds == ["start", "utterance"]
    audio = ev[1][1]
    assert 1.2 <= len(audio) / RATE <= 2.4                  # the words, a little lead-in and the pause
    assert feed(ep, hush(2.0)) == []                        # silence alone says nothing
    assert feed(ep, hush(0.5) + tone(0.05) + hush(1.0)) == []   # a click isn't a turn


def test_her_own_voice_doesnt_interrupt_but_you_do():
    talking = {"on": True}
    ep = Endpointer(lambda: talking["on"])
    feed(ep, hush(1.0))
    assert feed(ep, tone(1.0, amp=500) + hush(0.3)) == []   # her voice leaking past the echo canceller
    ev = feed(ep, tone(0.6, amp=8000))
    assert [e[0] for e in ev] == ["barge"]                    # you, loud and long enough
    talking["on"] = False
    ev = feed(ep, hush(1.0))
    assert [e[0] for e in ev] == ["utterance"]


class Phone:
    def __init__(self):
        self.got = []

    def json(self, d):
        self.got.append(d)

    def bytes(self, b):
        self.got.append(b)

    def kinds(self):
        return [g["type"] if isinstance(g, dict) else "wav" for g in self.got]


def wav(text):
    return remote.encode_wav(np.zeros(int(0.1 * len(text) * 22050 / 10), np.float32), 22050)


def make(reply="Okay! That sounds fun. Tell me more.", heard="how was your day", answer=None):
    phone = Phone()

    def default_answer(text, feed):
        for piece in reply.split(" "):
            feed(piece + " ")
        return reply

    call = LiveCall(phone.json, phone.bytes, lambda audio: heard, answer or default_answer, wav,
                    ends=ENDS, threaded=False)
    return call, phone


def test_each_sentence_goes_out_as_soon_as_it_is_written():
    call, phone = make()
    call.turn(np.zeros(16000, np.float32))
    call.stream._q.join()
    assert phone.kinds() == ["heard", "say", "wav", "say", "wav", "say", "wav", "done"]
    says = [g["text"] for g in phone.got if isinstance(g, dict) and g["type"] == "say"]
    assert says == ["Okay!", "That sounds fun.", "Tell me more."]
    assert call.is_speaking()
    call.on_message({"type": "played"})
    assert not call.is_speaking()


def test_talking_over_her_drops_the_rest():
    holder = {}

    def answer(text, feed):
        feed("First sentence here. ")
        holder["call"].stream._q.join()
        holder["call"].barge()                                 # you start talking
        feed("Second one never goes out. ")
        return "First sentence here. Second one never goes out."

    call, phone = make(answer=answer)
    holder["call"] = call
    call.turn(np.zeros(16000, np.float32))
    assert phone.kinds() == ["heard", "say", "wav", "stop", "done"]
    assert phone.got[-1]["cut"] is True and not call.is_speaking()


def test_junk_is_ignored_and_bye_ends_the_call():
    call, phone = make(heard="Thank you.")
    call.turn(np.zeros(16000, np.float32))
    assert phone.got == []
    call, phone = make(heard="okay I gotta go, bye!", reply="Bye! Talk soon.")
    call.turn(np.zeros(16000, np.float32))
    assert phone.got[-1] == {"type": "done", "reply": "Bye! Talk soon.", "end": True, "cut": False} and call.ended


def test_three_quiet_minutes_end_it():
    t = {"now": 0.0}
    phone = Phone()
    call = LiveCall(phone.json, phone.bytes, None, None, wav, clock=lambda: t["now"], threaded=False)
    call.on_audio(hush(0.2))
    t["now"] = 200
    call.on_audio(hush(0.2))
    assert call.ended and phone.got[-1] == {"type": "end"}


def test_wav_seconds():
    assert abs(wav_seconds(remote.encode_wav(np.zeros(22050, np.float32), 22050)) - 1.0) < 1e-6


def test_the_live_endpoint(monkeypatch):
    from types import SimpleNamespace

    from test_sanae import api_client

    import sanae.tts as tts

    monkeypatch.setattr(tts, "make_voice", lambda cfg: SimpleNamespace(
        synthesize=lambda text: (np.zeros(2205, np.float32), 22050)))
    seen = []

    def run_command(text, source="dashboard", photo=None, on_text=None):
        seen.append((text, source))
        if on_text:
            on_text("[happy] Sounds great. ")
        return "Sounds great."

    client, rt = api_client(run_command=run_command)
    rt.ctx.stt = SimpleNamespace(whisper=lambda audio, prompt=None: "let's talk")
    rt.ctx.agent = SimpleNamespace(add_said=lambda *a: None, persona=None, calm=None)
    with client.websocket_connect("/api/call/live", headers={"host": "127.0.0.1:8765"}) as ws:
        first = ws.receive_json()
        assert first["type"] in ("say", "emotion")
        while True:                                     # her hello
            m = ws.receive()
            if m.get("text") and json.loads(m["text"])["type"] == "done":
                break
        ws.send_json({"type": "played"})
        ws.send_bytes(hush(0.5) + tone(1.0) + hush(1.2))
        got = []
        while not got or got[-1] != "done":
            m = ws.receive()
            got.append(json.loads(m["text"])["type"] if m.get("text") else "wav")
        assert got[:2] == ["speech", "heard"] and "wav" in got
        assert seen == [("let's talk", "call")]
        ws.send_json({"type": "bye"})


def test_a_dangling_turn_waits_for_the_rest():
    heard = iter(["By the way.", "what other words do you know?"])
    got = []
    phone = Phone()
    t = {"now": 0.0}

    def answer(text, feed):
        got.append(text)
        return "Sora, tsuki and neko."

    call = LiveCall(phone.json, phone.bytes, lambda a: next(heard), answer, wav, clock=lambda: t["now"],
                    threaded=False, sleep=lambda s: t.__setitem__("now", t["now"] + s))
    call._q.put(np.zeros(1600, np.float32))           # the rest arrives while it waits
    call.turn(np.zeros(1600, np.float32))
    assert got == ["By the way. what other words do you know?"]


def test_a_finished_turn_doesnt_wait():
    call, phone = make(heard="How was your day?")
    t0 = __import__("time").time()
    call.turn(np.zeros(1600, np.float32))
    assert __import__("time").time() - t0 < 1.0


def test_talking_over_her_trims_what_she_remembers():
    cuts = []
    t = {"now": 0.0}
    phone = Phone()
    call = LiveCall(phone.json, phone.bytes, lambda a: "talk to animals", lambda text, feed: (
        feed("Great choice! "), feed("I'd pick that too. "), feed("Next one: unlimited money or time? "),
        "Great choice! I'd pick that too. Next one: unlimited money or time?")[-1],
        wav, clock=lambda: t["now"], threaded=False, on_cut=cuts.append)
    call.turn(np.zeros(1600, np.float32))
    call.stream._q.join()
    first = call._sent[0][0]
    t["now"] = first + 0.05                            # they cut in during the first sentence (0.13 s long)
    call.barge()
    assert cuts == ["Great choice!"]


def test_conversation_cut_last():
    from sanae.conversation import Conversation

    c = Conversation()
    c.add([{"role": "user", "content": "talk to animals"},
           {"role": "assistant", "content": "[happy] Great choice! Next one: money or time?"}])
    c.cut_last("Great choice!")
    assert c.turns[-1][-1]["content"].startswith("Great choice! — (they talked over you")
