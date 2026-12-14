"""Her expressive voice (tts.engine: qwen), with Piper as the instant fallback.

The 0.6B Qwen3-TTS model runs in its own process (voiceserver.py, its own venv). For each line it copies
an acted clip in her voice that fits her emotion (models/voice/sanae/<mood>.wav, recorded once by the
1.7B voice designer, scripts/make_voice.py), so she takes her time when sleepy and brightens when excited.
  - laughs: "haha" / "hehe" in her words become a real recorded giggle or laugh (the 0.6B reads
    written laughter out like words)
  - soft moods (sad, sleepy): a line that came out rushed is gently slowed (at most ~10 %)
  - short lines she says often are kept as audio (data/voice-cache) and play instantly afterwards
  - prepare(): the next sentence is made while the current one plays
  - off the GPU when it's needed elsewhere (games, training, "go to sleep"): release() ends the
    process; meanwhile, and while it loads (~15 s), Piper speaks
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import random
import re
import subprocess
import threading
import time
import wave
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .config import resolve_path

log = logging.getLogger(__name__)

SR = 24000
# Her emotion tag -> the acted clip the 0.6B copies (tags.EMOTIONS)
MOODS = {"neutral": "neutral", "happy": "happy", "laugh": "laugh", "shy": "shy", "thinking": "thinking",
         "sad": "sad", "surprised": "surprised", "sleepy": "sleepy"}
SOFT = {"sad", "sleepy"}                    # moods that must never sound rushed
SOFT_MAX_RATE = 2.1                          # words per second; slower takes were the ones that felt right
MAX_STRETCH = 1.10
# Written laughter -> a recorded sound. hehe = a giggle; haha = a giggle or, less often, a real laugh.
LAUGH = re.compile(r"(?<![\w'])(?:a?(?:ha){2,}h?|(?:he){2,}h?|e?hehe+|tee-?hee|heh)(?![\w'])[\s,.!?…]*", re.I)
CACHE_WORDS = 8                              # lines this short are kept as audio
CACHE_KEEP = 400


def words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", text))


def split_laughs(text: str) -> list[tuple[str, str]]:
    """'Hahaha, no way!' -> [("sound", "haha"), ("text", "no way!")]."""
    out, pos = [], 0
    for m in LAUGH.finditer(text):
        before = text[pos:m.start()].strip(" ,")
        if before:
            out.append(("text", before))
        kind = "hehe" if re.match(r"\W*(?:e?he|tee|heh)", m.group(0), re.I) else "haha"
        out.append(("sound", kind))
        pos = m.end()
    rest = text[pos:].strip(" ,")
    if rest:
        out.append(("text", rest))
    return out


def stretch(audio: np.ndarray, factor: float, sr: int = SR) -> np.ndarray:
    """Slower by `factor` (> 1) with the pitch kept: overlap-add of 40 ms windows, each one placed where
    it lines up best with what's already there (WSOLA). Fine for the small changes used here."""
    if factor <= 1.001 or len(audio) < sr // 10:
        return audio
    win, hop_out = int(sr * 0.04), int(sr * 0.01)
    hop_in, tol = hop_out / factor, int(sr * 0.008)
    w = np.hanning(win * 2)[:win * 2].astype(np.float32)
    n_out = int(len(audio) * factor)
    out = np.zeros(n_out + 2 * win, np.float32)
    norm = np.zeros_like(out)
    prev = audio[:2 * win]
    pos_in, pos_out = 0.0, 0
    while True:
        target = int(pos_in)
        lo, hi = max(0, target - tol), min(len(audio) - 2 * win, target + tol)
        if hi < lo:
            break
        if pos_out and hi > lo:
            nat = prev[hop_out:hop_out + win]
            best, best_c = target, -1e9
            for s in range(lo, hi + 1, 2):
                c = float(np.dot(audio[s:s + win], nat))
                if c > best_c:
                    best, best_c = s, c
            target = best
        seg = audio[target:target + 2 * win]
        if len(seg) < 2 * win:
            break
        out[pos_out:pos_out + 2 * win] += seg * w
        norm[pos_out:pos_out + 2 * win] += w
        prev = seg
        pos_in += hop_in
        pos_out += hop_out
    norm[norm < 1e-3] = 1.0
    return (out / norm)[:n_out].astype(np.float32)


def read_wav(data: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(data)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32767


def write_wav(path: Path, audio: np.ndarray):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def rms(a: np.ndarray) -> float:
    return float(np.sqrt(np.mean(a ** 2))) if len(a) else 0.0


class VoiceProcess:
    """The voice server child process: started when she first speaks (if allowed), ended by release()."""

    def __init__(self, python: str, script: str, port: int, model: str, warm_ref: str = "", warm_text: str = "",
                 log_path: str = "logs/voice.log"):
        self.python, self.script, self.port, self.model = python, script, port, model
        self.warm_ref, self.warm_text, self.log_path = warm_ref, warm_text, log_path
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._ready = False
        self.failed_at = 0.0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _ping(self) -> dict | None:
        import urllib.request

        try:
            with urllib.request.urlopen(self.url + "/ping", timeout=0.5) as r:
                return json.loads(r.read())
        except Exception:
            return None

    def ready(self) -> bool:
        if self._ready and self.proc is not None and self.proc.poll() is None:
            return True
        self._ready = False
        if self.proc is not None and self.proc.poll() is None:
            info = self._ping()
            self._ready = bool(info and info.get("ready"))
            if info and info.get("error"):
                log.warning("voice: %s", info["error"])
                self.failed_at = time.time()
                self.stop()
        return self._ready

    def start(self):
        """Start loading in the background (no-op if running, or if it failed in the last 10 minutes)."""
        with self._lock:
            if self.proc is not None and self.proc.poll() is None:
                return
            if time.time() - self.failed_at < 600:
                return
            if os.environ.get("SANAE_LAB") and not os.environ.get("SANAE_VOICE_LAB"):
                return                                  # tests never load a model onto the GPU
            if not Path(self.python).exists():
                log.warning("voice: %s not found (run scripts/setup_voice.ps1); using Piper", self.python)
                self.failed_at = time.time()
                return
            path = resolve_path(self.log_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            out = open(path, "a", encoding="utf-8")
            # offline: the model is on disk already; asking Hugging Face for updates cost ~7 s per load
            env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
                   "HF_HUB_OFFLINE": "1"}
            env.pop("PYTHONPATH", None)
            flags = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
            self.proc = subprocess.Popen(
                [self.python, self.script, "--port", str(self.port), "--model", self.model, "--parent", str(os.getpid()),
                 "--warm-ref", self.warm_ref, "--warm-text", self.warm_text],
                stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, creationflags=flags,
                cwd=str(Path(self.script).parent))
            self._ready = False
            log.info("voice: loading %s (pid %s)", self.model, self.proc.pid)

    def stop(self):
        with self._lock:
            proc, self.proc, self._ready = self.proc, None, False
        if proc is None or proc.poll() is not None:
            return
        import urllib.request

        try:
            urllib.request.urlopen(urllib.request.Request(self.url + "/quit", data=b"{}", method="POST"), timeout=1)
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        log.info("voice: unloaded")

    def say(self, text: str, ref: str, ref_text: str, temperature: float, timeout: float = 30) -> np.ndarray:
        import urllib.request

        body = json.dumps({"text": text, "ref": ref, "ref_text": ref_text, "temperature": temperature}).encode()
        req = urllib.request.Request(self.url + "/say", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return read_wav(r.read())


_PROCESS: VoiceProcess | None = None
_PROCESS_LOCK = threading.Lock()


def shared_process(cfg_q: dict) -> VoiceProcess:
    """One voice process for the whole app (laptop speaker, calls, phone, voice notes)."""
    global _PROCESS
    with _PROCESS_LOCK:
        if _PROCESS is None:
            voice_dir = resolve_path(cfg_q.get("voice_dir", "models/voice/sanae"))
            texts = load_texts(voice_dir)
            _PROCESS = VoiceProcess(str(resolve_path(cfg_q.get("python", ".venv-voice/Scripts/python.exe"))),
                                    str(Path(__file__).with_name("voiceserver.py")), int(cfg_q.get("port", 8766)),
                                    cfg_q.get("model", "Qwen/Qwen3-TTS-12Hz-0.6B-Base"),
                                    str(voice_dir / "neutral.wav"), texts.get("neutral", ""))
        return _PROCESS


def load_texts(voice_dir: Path) -> dict:
    try:
        return json.loads((voice_dir / "texts.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


class QwenVoice:
    """synthesize(text) -> (audio, 24000), like the other voices; `mood` follows her emotion tag."""

    def __init__(self, cfg_q: dict, fallback=None, spellings: dict | None = None, allowed=None,
                 process: VoiceProcess | None = None, rng=None, cache_dir: str = "data/voice-cache"):
        self.cfg = cfg_q
        self.fallback = fallback
        self.allowed = allowed or (lambda: True)        # False while the GPU is needed elsewhere
        self.process = process or shared_process(cfg_q)
        self.voice_dir = resolve_path(cfg_q.get("voice_dir", "models/voice/sanae"))
        self.texts = load_texts(self.voice_dir)
        self.temperature = float(cfg_q.get("temperature", 0.7))
        self.say_as = dict(cfg_q.get("say_as") or {})   # her name etc. as plain spellings (Piper's are phonemes)
        self.spellings = {k: v for k, v in (spellings or {}).items() if not str(v).startswith("[[")}
        self.rng = rng or random.Random()
        self.mood = "neutral"
        self._style = None
        # per recording of her voice: new acted clips (scripts/make_voice.py) start a fresh cache
        version = hashlib.sha1(json.dumps(self.texts, sort_keys=True).encode()).hexdigest()[:8]
        self.cache_dir = resolve_path(cache_dir) / version if cfg_q.get("cache", True) else None
        self._index: dict | None = None
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="voice-prep")
        self._prepared: dict[tuple, Future] = {}
        self._sounds: dict[str, list[np.ndarray]] = {}
        self.name = "Qwen3-TTS 0.6B"

    # ----- style: kept for Piper (the fallback) and for the volume at night -----
    @property
    def style(self):
        return self._style

    @style.setter
    def style(self, value):
        self._style = value
        if self.fallback is not None and hasattr(self.fallback, "style"):
            self.fallback.style = value

    def release(self):
        """Off the GPU (a game, training, "go to sleep"); she speaks with Piper until it's allowed again."""
        self._prepared.clear()
        self.process.stop()

    def warm(self):
        if self.allowed():
            self.process.start()

    def wait_ready(self, timeout: float = 30, sleep=time.sleep) -> bool:
        """Load now and wait (her first words after starting up should be in her own voice).
        Gives up at once if the GPU isn't hers to use, and after `timeout` seconds."""
        end = time.time() + timeout
        while time.time() < end:
            if not self.allowed():
                return False
            if self.ready():
                return True
            if self.process.proc is None and time.time() - self.process.failed_at < 600:
                return False                         # can't load (no venv, or it just failed)
            sleep(0.25)
        return False

    def ready(self) -> bool:
        if not self.allowed():
            if self.process.proc is not None:
                self.release()
            return False
        if self.process.ready():
            return True
        self.process.start()
        return False

    # ----- the line -----
    def _clean(self, text: str) -> str:
        for word, spoken in {**self.spellings, **self.say_as}.items():
            text = re.sub(rf"\b{re.escape(word)}\b", spoken, text)
        return text

    def _ref(self) -> tuple[str, str]:
        mood = MOODS.get(self.mood, "neutral")
        path = self.voice_dir / f"{mood}.wav"
        if not path.exists():
            mood, path = "neutral", self.voice_dir / "neutral.wav"
        return str(path), self.texts.get(mood, "")

    def _sound(self, kind: str) -> np.ndarray | None:
        names = list(self.cfg.get("laughs", {}).get(kind) or (["giggle"] if kind == "hehe" else ["giggle", "giggle", "laugh"]))
        name = self.rng.choice(names)
        if name not in self._sounds:
            path = self.voice_dir / "sounds" / f"{name}.wav"
            self._sounds[name] = [read_wav(path.read_bytes())] if path.exists() else []
        clips = self._sounds[name]
        return clips[0] if clips else None

    def _speech(self, text: str) -> np.ndarray:
        """One stretch of words in her voice: from the cache, or made by the 0.6B."""
        key = self._key(text)
        cached = self._cached(key)
        if cached is not None:
            return cached
        ref, ref_text = self._ref()
        audio = self.process.say(text, ref, ref_text, self.temperature)
        if self.mood in SOFT and words(text) >= 3 and len(audio):
            rate = words(text) / (len(audio) / SR)
            if rate > SOFT_MAX_RATE:
                audio = stretch(audio, min(MAX_STRETCH, rate / SOFT_MAX_RATE))
        self._store(key, text, audio)
        return audio

    def _render(self, text: str) -> np.ndarray:
        parts, speech_level = [], 0.0
        pieces = split_laughs(text)
        made = [(kind, self._speech(v) if kind == "text" else v) for kind, v in pieces]
        speech_level = max((rms(a) for k, a in made if k == "text"), default=0.0)
        gap = np.zeros(int(SR * 0.12), np.float32)
        for kind, value in made:
            if kind == "sound":
                clip = self._sound(value)
                if clip is None:
                    continue
                if speech_level:
                    clip = clip * (speech_level / (rms(clip) + 1e-9)) * 0.85
                parts += [clip, gap]
            else:
                parts.append(value)
        return np.concatenate(parts) if parts else np.zeros(0, np.float32)

    def _key(self, text: str) -> tuple:
        return (MOODS.get(self.mood, "neutral"), re.sub(r"\s+", " ", text.strip().lower()))

    def prepare(self, text: str):
        """Start making this line now (while the one before it plays)."""
        if not text or not self.ready():
            return
        text = self._clean(text)
        key = self._key(text)
        if key not in self._prepared:
            mood = self.mood
            self._prepared[key] = self._pool.submit(self._render_as, text, mood)
            while len(self._prepared) > 8:
                self._prepared.pop(next(iter(self._prepared)))

    def _render_as(self, text: str, mood: str) -> np.ndarray:
        old, self.mood = self.mood, mood
        try:
            return self._render(text)
        finally:
            self.mood = old

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        if self.ready():
            text_q = self._clean(text)
            try:
                job = self._prepared.pop(self._key(text_q), None)
                audio = job.result(timeout=30) if job is not None else self._render(text_q)
                if len(audio):
                    volume = (self._style or (1, 1, 1, 1.0))[3]
                    return (audio * volume).astype(np.float32), SR
            except Exception as exc:
                log.warning("voice failed (%s); Piper says this one", exc)
                if not self.process.ready():
                    self.process.failed_at = time.time()
        if self.fallback is None:
            raise RuntimeError("her voice isn't loaded and there is no fallback")
        return self.fallback.synthesize(text)

    # ----- lines she says often: kept as audio -----
    def _load_index(self) -> dict:
        if self._index is None:
            self._index = {}
            if self.cache_dir is not None:
                try:
                    self._index = json.loads((self.cache_dir / "index.json").read_text(encoding="utf-8"))
                except Exception:
                    self._index = {}
        return self._index

    @staticmethod
    def _name(key: tuple) -> str:
        return hashlib.sha1("|".join(key).encode()).hexdigest()[:16]

    def _cached(self, key: tuple) -> np.ndarray | None:
        if self.cache_dir is None or words(key[1]) > CACHE_WORDS:
            return None
        entry = self._load_index().get(self._name(key))
        path = self.cache_dir / f"{self._name(key)}.wav"
        if entry is None or not path.exists():
            return None
        entry["uses"] = entry.get("uses", 0) + 1
        entry["last"] = time.time()
        self._save_index()
        return read_wav(path.read_bytes())

    def _store(self, key: tuple, text: str, audio: np.ndarray):
        if self.cache_dir is None or words(text) > CACHE_WORDS or not len(audio):
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            name = self._name(key)
            write_wav(self.cache_dir / f"{name}.wav", audio)
            index = self._load_index()
            index[name] = {"mood": key[0], "text": key[1], "uses": 1, "last": time.time()}
            if len(index) > CACHE_KEEP:
                for old in sorted(index, key=lambda n: index[n].get("last", 0))[:len(index) - CACHE_KEEP]:
                    index.pop(old, None)
                    (self.cache_dir / f"{old}.wav").unlink(missing_ok=True)
            self._save_index()
        except Exception as exc:
            log.debug("voice cache: %s", exc)

    def _save_index(self):
        try:
            (self.cache_dir / "index.json").write_text(json.dumps(self._index), encoding="utf-8")
        except Exception as exc:
            log.debug("voice cache index: %s", exc)
