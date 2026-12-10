"""Her expressive voice (qwenvoice.py) with a fake voice process: acted clip per emotion, real laughs,
soft moods never rushed, short lines replayed from the cache, Piper whenever the GPU voice is off."""
import json
import wave
from types import SimpleNamespace

import numpy as np

from sanae.qwenvoice import SR, QwenVoice, split_laughs, stretch, words
from sanae.speech import SentenceSpeaker, first_clause


class FakeProcess:
    def __init__(self, per_word=0.25, ready=True):
        self.per_word, self.is_ready, self.calls, self.proc, self.failed_at = per_word, ready, [], None, 0.0
        self.started = self.stopped = 0

    def ready(self):
        return self.is_ready

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1
        self.is_ready = False

    def say(self, text, ref, ref_text, temperature):
        self.calls.append((text, ref, ref_text, temperature))
        n = int(SR * self.per_word * max(1, words(text)))
        return (0.3 * np.sin(np.arange(n) * 2 * np.pi * 220 / SR)).astype(np.float32)


class FakePiper:
    style = None

    def synthesize(self, text):
        return np.ones(100, np.float32), 22050


def wav(path, seconds=0.5, level=0.2):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.full(int(SR * seconds), level) * 32767).astype("<i2").tobytes())


def make(tmp_path, allowed=lambda: True, **kw):
    d = tmp_path / "voice"
    for mood in ("neutral", "happy", "sad", "sleepy", "laugh"):
        wav(d / f"{mood}.wav")
    wav(d / "sounds" / "giggle.wav", 0.4)
    wav(d / "sounds" / "laugh.wav", 0.6)
    (d / "texts.json").write_text(json.dumps({m: f"{m} words" for m in ("neutral", "happy", "sad", "sleepy", "laugh")}))
    proc = FakeProcess(**kw)
    cfg = {"voice_dir": str(d), "temperature": 0.7, "say_as": {"Sanae": "Sah-nye"}, "cache": True}
    v = QwenVoice(cfg, fallback=FakePiper(), spellings={"Sanae": "[[ sɑnˈaɪ ]]"}, allowed=allowed, process=proc,
                  cache_dir=str(tmp_path / "cache"))
    return v, proc


def test_laughs_in_her_words_become_sounds():
    assert split_laughs("Hahaha, no way!") == [("sound", "haha"), ("text", "no way!")]
    assert split_laughs("That's so you, hehe.") == [("text", "That's so you"), ("sound", "hehe")]
    assert split_laughs("Okay then.") == [("text", "Okay then.")]
    assert split_laughs("The harbor has a hatch.") == [("text", "The harbor has a hatch.")]   # not laughs


def test_each_emotion_copies_its_acted_clip_and_unknown_ones_fall_back(tmp_path):
    v, proc = make(tmp_path)
    v.mood = "sad"
    v.synthesize("I'm right here with you.")
    v.mood = "shy"                                     # no shy clip in this voice -> neutral
    v.synthesize("You think so?")
    assert proc.calls[0][1].endswith("sad.wav") and proc.calls[0][2] == "sad words" and proc.calls[0][3] == 0.7
    assert proc.calls[1][1].endswith("neutral.wav")


def test_a_laugh_is_a_recording_not_read_out(tmp_path):
    v, proc = make(tmp_path)
    v.mood = "laugh"
    audio, sr = v.synthesize("Hehe, you put salt in your coffee?")
    assert [c[0] for c in proc.calls] == ["you put salt in your coffee?"]
    assert sr == SR and len(audio) > SR * 0.25 * 6 + SR * 0.4        # the giggle is in front


def test_her_name_is_spelled_for_this_voice(tmp_path):
    v, proc = make(tmp_path)
    v.synthesize("Sanae is here for you.")
    assert proc.calls[0][0] == "Sah-nye is here for you."


def test_soft_moods_are_never_rushed(tmp_path):
    v, proc = make(tmp_path, per_word=0.25)                # 4 words a second: too fast for a soft line
    v.mood = "sad"
    audio, _ = v.synthesize("It's okay, take your time with it.")
    assert len(audio) / SR > 7 * 0.25 * 1.05
    v.mood = "happy"
    audio, _ = v.synthesize("Wait, you actually won that?")   # lively moods stay as they came
    assert abs(len(audio) / SR - 5 * 0.25) < 0.01


def test_stretch_keeps_the_pitch():
    tone = (0.5 * np.sin(np.arange(SR) * 2 * np.pi * 200 / SR)).astype(np.float32)
    slow = stretch(tone, 1.1)
    assert abs(len(slow) / len(tone) - 1.1) < 0.02
    spectrum = np.abs(np.fft.rfft(slow[2000:-2000]))
    peak_hz = np.argmax(spectrum) * SR / len(slow[2000:-2000])
    assert abs(peak_hz - 200) < 10


def test_short_lines_are_replayed_from_the_cache(tmp_path):
    v, proc = make(tmp_path)
    first, _ = v.synthesize("Okay, done.")
    again, _ = v.synthesize("okay,  done.")
    assert len(proc.calls) == 1 and np.allclose(first, again, atol=1e-3)
    v.synthesize("This line is a good deal longer than eight words, so it is never kept.")
    v.synthesize("This line is a good deal longer than eight words, so it is never kept.")
    assert len(proc.calls) == 3
    v.mood = "sad"
    v.synthesize("Okay, done.")                       # the same words in another mood are another line
    assert len(proc.calls) == 4


def test_piper_speaks_while_the_gpu_is_needed_elsewhere(tmp_path):
    gpu = {"ok": False}
    v, proc = make(tmp_path, allowed=lambda: gpu["ok"])
    audio, sr = v.synthesize("Hello there, you.")
    assert sr == 22050 and proc.calls == [] and proc.started == 0
    gpu["ok"] = True
    proc.is_ready = False                             # still loading: Piper, and the load is started
    assert v.synthesize("Hello there, you.")[1] == 22050 and proc.started == 1
    proc.is_ready = True
    assert v.synthesize("Hello there, you.")[1] == SR
    v.release()
    assert proc.stopped == 1


def test_a_prepared_line_is_used_and_night_volume_applies(tmp_path):
    v, proc = make(tmp_path)
    v.style = (1, 1, 1, 0.5)
    v.prepare("And then what happened?")
    v._prepared[v._key("And then what happened?")].result(timeout=5)
    audio, _ = v.synthesize("And then what happened?")
    assert len(proc.calls) == 1 and abs(float(np.max(np.abs(audio))) - 0.15) < 0.01


def test_first_clause_split():
    assert first_clause("Ohhh, so you did finally open the assignment?") == ("Ohhh,", "so you did finally open the assignment?")
    assert first_clause("Hey... that sounds really hard.") == ("Hey...", "that sounds really hard.")
    assert first_clause("Okay, done.") is None                                      # the rest is too short
    assert first_clause("So the sender basically halves its window and keeps going, which is faster.") is None


def test_sentence_speaker_starts_on_the_first_clause_and_prepares_ahead():
    said, prepared = [], []
    s = SentenceSpeaker(lambda x: said.append(x), prepared.append)
    s.split_first = True
    s.feed("Ohhh, so you did finally open the assignment? Wow, I'm impressed. ")
    s.finish("Ohhh, so you did finally open the assignment? Wow, I'm impressed.")
    assert said == ["Ohhh,", "so you did finally open the assignment?", "Wow, I'm impressed."]
    assert prepared == said


def test_speaker_decides_the_little_front_sound_once():
    from sanae.tts import Speaker

    prepared = []
    sp = Speaker.__new__(Speaker)
    sp.piper = SimpleNamespace(prepare=prepared.append, style=None, mood="neutral")
    sp.emotion, sp._fresh, sp.sounds = "laugh", True, 1.0
    sp._rng = __import__("random").Random(1)
    sp.prepare("That's so you.")
    assert prepared[0].endswith("That's so you.") and prepared[0] != "That's so you."   # e.g. "Hehe, That's so you."
    assert sp._dress("That's so you.") == prepared[0]                                     # spoken as prepared


def test_make_voice_picks_the_expressive_voice(tmp_path, monkeypatch):
    import sanae.qwenvoice as qv
    from sanae.tts import make_voice

    monkeypatch.setattr(qv, "_PROCESS", FakeProcess())
    v = make_voice({"engine": "qwen", "piper_voice": str(tmp_path / "missing.onnx"),
                    "qwen": {"voice_dir": str(tmp_path)}}, allowed=lambda: False)
    assert isinstance(v, QwenVoice)


def test_the_speaker_builds_the_expressive_voice(tmp_path, monkeypatch):
    import sanae.qwenvoice as qv
    from sanae.tts import Speaker

    monkeypatch.setattr(qv, "_PROCESS", FakeProcess())
    sp = Speaker("qwen", cfg_tts={"engine": "qwen", "piper_voice": str(tmp_path / "missing.onnx"),
                                  "qwen": {"voice_dir": str(tmp_path)}})
    assert isinstance(sp.piper, QwenVoice) and sp.sapi is None


def test_waiting_for_her_voice_at_start_up(tmp_path):
    gpu = {"ok": True}
    v, proc = make(tmp_path, allowed=lambda: gpu["ok"])
    proc.is_ready = False
    ticks = []

    def sleep(s):                       # it becomes ready after a few checks
        ticks.append(s)
        if len(ticks) == 3:
            proc.is_ready = True

    proc.proc = object()
    assert v.wait_ready(5, sleep=sleep) and proc.started >= 1
    gpu["ok"] = False                   # a game is running: don't wait at all
    proc.is_ready = False
    assert not v.wait_ready(5, sleep=lambda s: (_ for _ in ()).throw(AssertionError("waited")))
