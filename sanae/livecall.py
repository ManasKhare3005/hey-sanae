"""A live call with her: audio both ways over one WebSocket (/api/call/live), like an online call.

The phone streams its mic (16 kHz PCM16, echo-cancelled) the whole time. Here an Endpointer
finds where you start and stop talking; each finished turn is transcribed, answered by the
agent while it streams, and every sentence goes back as its own WAV as soon as it's ready, so
she starts talking after the first sentence instead of the whole reply. Talk over her and she
stops: the phone drops what it hasn't played and the rest of the reply is never synthesized.

Protocol (server -> phone): JSON {"type": "say", "text"} then the sentence's WAV (binary);
"speech" (you started talking), "heard" {text}, "emotion" {emotion}, "done" {reply, end},
"stop" (you talked over her: drop the queue), "end" (hang up after playing).
Phone -> server: binary PCM16 mono 16 kHz; JSON "played" (its queue ran dry), "bye".
"""
from __future__ import annotations

import collections
import logging
import queue
import re
import threading
import time
from typing import Callable

import numpy as np

from .speech import SentenceSpeaker

log = logging.getLogger(__name__)

RATE = 16000
CHUNK = 320                     # 20 ms
QUIET_S = 180                   # nobody talked for 3 minutes: the call ends
JUNK = {"", "you", "uh", "um", "hmm", "thank you", "thanks", "bye bye bye"}


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x.astype(np.float32) ** 2)) + 1e-9)


class Endpointer:
    """Where you start and stop talking, from a stream of PCM16. While she talks (is_speaking())
    it takes louder, longer speech to count, so her voice leaking past the echo canceller
    doesn't interrupt her: that's a barge-in, and the turn starts right there."""

    def __init__(self, is_speaking: Callable[[], bool] = lambda: False, silence_s: float = 0.8,
                 min_speech_s: float = 0.25, start_s: float = 0.1, barge_s: float = 0.3, preroll_s: float = 0.3,
                 max_s: float = 30.0, sensitivity: float = 3.0, floor: float = 250.0,
                 barge_sensitivity: float = 5.0, barge_floor: float = 700.0):
        self.is_speaking = is_speaking
        self.silence_s, self.min_speech_s, self.start_s, self.barge_s = silence_s, min_speech_s, start_s, barge_s
        self.max_s, self.sensitivity, self.floor = max_s, sensitivity, floor
        self.barge_sensitivity, self.barge_floor = barge_sensitivity, barge_floor
        self.noise = floor / sensitivity
        self._pending = np.zeros(0, np.int16)
        self._pre: collections.deque = collections.deque(maxlen=max(1, int(preroll_s * RATE / CHUNK)))
        self._frames: list[np.ndarray] = []
        self._in = False
        self._loud_run = self._silent = self._voiced = self._total = 0.0

    def threshold(self, barge: bool = False) -> float:
        if barge:
            return max(self.noise * self.barge_sensitivity, self.barge_floor)
        return max(self.noise * self.sensitivity, self.floor)

    def feed(self, pcm: bytes) -> list[tuple]:
        """Some mic audio -> events: ("start",), ("barge",), ("utterance", float32 audio)."""
        x = np.concatenate([self._pending, np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16)])
        n = len(x) // CHUNK * CHUNK
        self._pending = x[n:]
        events = []
        for i in range(0, n, CHUNK):
            ev = self._chunk(x[i:i + CHUNK])
            if ev:
                events.append(ev)
        return events

    def _chunk(self, c: np.ndarray):
        dt = CHUNK / RATE
        r = rms(c)
        if not self._in:
            self._pre.append(c)
            barge = self.is_speaking()
            if r > self.threshold(barge):
                self._loud_run += dt
            else:
                self._loud_run = 0.0
                if not barge:                            # her voice must not raise the noise floor
                    self.noise = 0.98 * self.noise + 0.02 * r
            if self._loud_run >= (self.barge_s if barge else self.start_s):
                self._in, self._frames = True, list(self._pre)
                self._voiced, self._silent, self._total = self._loud_run, 0.0, len(self._frames) * dt
                self._loud_run = 0.0
                return ("barge",) if barge else ("start",)
            return None
        self._frames.append(c)
        self._total += dt
        if r > self.threshold():
            self._silent = 0.0
            self._voiced += dt
        else:
            self._silent += dt
        if self._silent >= self.silence_s or self._total >= self.max_s:
            frames, voiced = self._frames, self._voiced
            self._in, self._frames, self._pre = False, [], collections.deque(maxlen=self._pre.maxlen)
            if voiced < self.min_speech_s:
                return None                              # a click or a cough
            return ("utterance", np.concatenate(frames).astype(np.float32) / 32768.0)
        return None


class LiveCall:
    """One call. send_json / send_bytes go to the phone (any thread); transcribe(audio) -> text;
    answer(text, on_text) -> her reply (on_text gets the reply while it's written, tags already off);
    synth(sentence) -> WAV bytes."""

    def __init__(self, send_json, send_bytes, transcribe, answer, synth, ends: re.Pattern | None = None,
                 clock=time.time, threaded: bool = True):
        self.send_json, self.send_bytes = send_json, send_bytes
        self.transcribe, self.answer, self.synth = transcribe, answer, synth
        self.ends, self.clock = ends, clock
        self.endpointer = Endpointer(self.is_speaking)
        self.stream: SentenceSpeaker | None = None
        self.ended = False
        self.last = clock()
        self._speaking = False
        self._speak_until = 0.0
        self._lock = threading.Lock()
        self._q: queue.Queue = queue.Queue()
        if threaded:
            threading.Thread(target=self._work, name="live-call", daemon=True).start()

    # ----- her side -----
    def is_speaking(self) -> bool:
        return self._speaking and self.clock() < self._speak_until + 3.0

    def _say(self, sentence: str) -> str | None:
        stream = self.stream
        if stream is not None and stream.interrupted:
            return "stop"
        wav = self.synth(sentence)
        if not wav or (stream is not None and stream.interrupted):
            return "stop" if stream is not None and stream.interrupted else None
        with self._lock:
            now = self.clock()
            self._speak_until = max(self._speak_until, now) + wav_seconds(wav)
            self._speaking = True
        self.send_json({"type": "say", "text": sentence})
        self.send_bytes(wav)
        return None

    def hello(self, line: str, emotion: str = ""):
        """Her first words when the call connects."""
        if emotion:
            self.send_json({"type": "emotion", "emotion": emotion})
        self._say(line)
        self.send_json({"type": "done", "reply": line, "end": False})

    # ----- your side -----
    def on_audio(self, pcm: bytes):
        for ev in self.endpointer.feed(pcm):
            if ev[0] == "barge":
                self.barge()
                self.send_json({"type": "speech"})
            elif ev[0] == "start":
                self.send_json({"type": "speech"})
            else:
                self.last = self.clock()
                self._q.put(ev[1])
        if not self.ended and not self.is_speaking() and self._q.empty() and self.clock() - self.last > QUIET_S:
            self.end()

    def on_message(self, msg: dict):
        kind = msg.get("type")
        if kind == "played":
            with self._lock:
                self._speaking = False
        elif kind == "bye":
            self.end(tell=False)

    def barge(self):
        """You talked over her: stop now, and drop the rest of this reply."""
        with self._lock:
            self._speaking = False
        if self.stream is not None:
            self.stream.interrupted = "stop"
        self.send_json({"type": "stop"})

    def end(self, tell: bool = True):
        if self.ended:
            return
        self.ended = True
        self._q.put(None)
        if tell:
            self.send_json({"type": "end"})

    # ----- a turn -----
    def _work(self):
        while True:
            audio = self._q.get()
            if audio is None:
                return
            try:
                self.turn(audio)
            except Exception:
                log.exception("live call: a turn failed")
                self.send_json({"type": "error", "text": "Sorry, I lost that. Say it again?"})

    def turn(self, audio: np.ndarray):
        text = (self.transcribe(audio) or "").strip()
        if text.lower().strip(" .!?,") in JUNK:
            return
        self.last = self.clock()
        self.send_json({"type": "heard", "text": text})
        self.stream = stream = SentenceSpeaker(self._say)
        reply = self.answer(text, stream.feed)
        cut = stream.finish(reply or "")
        end = bool(self.ends.search(text)) if self.ends is not None else False
        self.send_json({"type": "done", "reply": reply or "", "end": end, "cut": bool(cut)})
        if end:
            self.end(tell=False)


def wav_seconds(wav: bytes) -> float:
    """Length of a PCM16 mono WAV from its header (44-byte canonical header)."""
    if len(wav) < 44:
        return 0.0
    rate = int.from_bytes(wav[24:28], "little") or RATE
    return (len(wav) - 44) / 2 / rate
