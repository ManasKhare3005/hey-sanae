"""Speech-to-text, offline. Two engines, picked per recording:

- Moonshine (sherpa-onnx): ~0.2 s for a short command. Its cost scales with the length of
  what you said; Whisper always processes a fixed 30 s window (~1.8 s on this laptop).
- Whisper small.en (faster-whisper): much better on quiet or noisy speech.

Measured on synthetic test commands: equal accuracy down to ~10 dB signal-to-noise. But
on Alex's real voice Moonshine misheard a lot ("close this tab" -> "close the staircase",
"search" -> "third"), so Whisper is the default and Moonshine is opt-in (stt.fast_model_dir).

GPU (stt.gpu, RTX 5070 laptop, 2026-12): Whisper small.en takes 0.11 s on the GPU vs 1.46 s on the
CPU (same words; large-v3-turbo / distil-large-v3.5 were no more accurate on 48 test clips with
noise, and hold ~1 GB instead of ~0.6 GB). The CPU copy stays loaded as the always-ready fallback.
The GPU copy is loaded in the background when she starts listening (you're still talking while it
loads, ~1.5 s), dropped after `idle_min` without use, and dropped at once when another app needs the
GPU (gpuguard). Not ready yet / not allowed / failed -> the CPU copy answers.
"""
from __future__ import annotations

import glob
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from .config import resolve_path

log = logging.getLogger(__name__)


def snr_db(audio: np.ndarray, frame: int = 1280) -> float:
    """Rough signal-to-noise of a recording: loud 80 ms frames vs quiet ones. Recordings
    always include some lead-in/trailing silence, so both ends are present."""
    n = len(audio) // frame
    if n < 5:
        return 0.0
    energy = np.sqrt((audio[: n * frame].reshape(n, frame).astype(np.float64) ** 2).mean(axis=1))
    peak = np.abs(audio).max()
    # Some mics gate silence to (near) digital zero, which would make any recording look
    # perfectly clean; never assume the noise is quieter than -65 dB below full scale
    full_scale = 1.0 if peak <= 1.0 else 32768.0
    floor = max(np.percentile(energy, 10), full_scale * 10 ** (-65 / 20))
    return float(20 * np.log10(max(np.percentile(energy, 90), 1e-9) / floor))


class Moonshine:
    def __init__(self, model_dir: str | Path, threads: int = 4):
        import sherpa_onnx

        d = resolve_path(model_dir)
        if not (d / "tokens.txt").exists():
            raise FileNotFoundError(f"Moonshine model not found in {d}")
        self.rec = sherpa_onnx.OfflineRecognizer.from_moonshine(
            preprocessor=str(d / "preprocess.onnx"), encoder=str(d / "encode.int8.onnx"),
            uncached_decoder=str(d / "uncached_decode.int8.onnx"), cached_decoder=str(d / "cached_decode.int8.onnx"),
            tokens=str(d / "tokens.txt"), num_threads=threads)

    def transcribe(self, audio: np.ndarray) -> str:
        s = self.rec.create_stream()
        s.accept_waveform(16000, audio)
        self.rec.decode_stream(s)
        return s.result.text.strip()


def cuda_ready() -> bool:
    """CUDA usable for CTranslate2 (Whisper): the NVIDIA cuBLAS/cuDNN wheels' DLLs on the search
    path (pip installs them under site-packages/nvidia/*/bin, which Windows doesn't look in)."""
    try:
        if os.name == "nt":
            for d in glob.glob(os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "*", "bin")):
                if d not in os.environ.get("PATH", ""):
                    os.add_dll_directory(d)
                    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception as exc:                               # no CUDA wheels, no driver
        log.debug("CUDA not usable for Whisper: %s", exc)
        return False


class GpuWhisper:
    """The GPU copy of Whisper, loaded on demand and put away when idle or when the GPU is wanted."""

    def __init__(self, model: str, compute_type: str = "float16", idle_s: float = 600,
                 allowed: Callable[[], bool] | None = None, loader=None):
        self.model_name, self.compute_type, self.idle_s = model, compute_type, idle_s
        self.allowed = allowed or (lambda: True)
        self._loader = loader                  # tests: a fake WhisperModel factory
        self.model = None
        self.last_used = 0.0
        self._lock = threading.Lock()
        self._loading = False
        self._watch: threading.Thread | None = None

    def _make(self):
        if self._loader is not None:
            return self._loader()
        from faster_whisper import WhisperModel

        return WhisperModel(self.model_name, device="cuda", compute_type=self.compute_type)

    def warm(self):
        """Start loading in the background (no wait). Already loaded -> just counts as used."""
        self.last_used = time.monotonic()
        with self._lock:
            if self.model is not None or self._loading or not self.allowed():
                return
            self._loading = True
        threading.Thread(target=self._load, name="whisper-gpu-load", daemon=True).start()

    def _load(self):
        t0 = time.perf_counter()
        try:
            model = self._make()
        except Exception as exc:
            log.warning("Whisper on the GPU unavailable (%s); staying on the CPU", exc)
            model = None
        with self._lock:
            self._loading = False
            if model is not None and self.allowed():
                self.model = model
                log.info("whisper %s on the GPU in %.1fs", self.model_name, time.perf_counter() - t0)
        if self.model is not None and self._watch is None:
            self._watch = threading.Thread(target=self._idle_loop, name="whisper-gpu-idle", daemon=True)
            self._watch.start()

    def ready(self):
        """The loaded GPU model if it may be used now, else None."""
        with self._lock:
            if self.model is None:
                return None
            if not self.allowed():
                self.model = None
                log.info("whisper left the GPU: another app needs it")
                return None
            self.last_used = time.monotonic()
            return self.model

    def release(self, why: str = ""):
        with self._lock:
            if self.model is None:
                return
            self.model = None                  # CTranslate2 frees the VRAM when the model is dropped
        log.info("whisper left the GPU%s", f" ({why})" if why else "")

    def check_idle(self) -> bool:
        """Put the GPU copy away if it hasn't been used for idle_s. True if it was released."""
        if self.model is not None and time.monotonic() - self.last_used >= self.idle_s:
            self.release(f"idle {self.idle_s / 60:.0f} min")
            return True
        return False

    def _idle_loop(self):
        while True:
            time.sleep(min(30.0, max(1.0, self.idle_s / 4)))
            self.check_idle()


class SpeechToText:
    def __init__(self, model: str = "small.en", device: str = "cpu", compute_type: str = "int8",
                 fast_model_dir: str | None = None, fast_min_snr_db: float = 12.0, prompt: str | None = None,
                 cpu_threads: int = 0, gpu: dict | None = None, gpu_allowed: Callable[[], bool] | None = None):
        from faster_whisper import WhisperModel

        log.info("loading whisper %s on %s (%s)", model, device, compute_type)
        # cpu_threads 0 = CTranslate2's default (4). 6 measured best with the avatar running (it sits on
        # the E-cores): 4 threads let the avatar's work land on Whisper's cores (+32% time), 6 was +3%
        self.model = WhisperModel(model, device=device, compute_type=compute_type, cpu_threads=cpu_threads)
        self.fast = None
        self.fast_min_snr_db = fast_min_snr_db
        # A hint about the vocabulary to expect (commands, app/site names). Measured: word
        # errors on quiet speech 23.8% -> 19.3%, no change on clear speech, no invented text
        self.prompt = prompt or None
        # () -> the chat going on right now ("" if none): added to the prompt so Whisper hears words
        # that fit it (main sets this to Conversation.lately)
        self.context = None
        if fast_model_dir:
            try:
                self.fast = Moonshine(fast_model_dir)
                log.info("fast speech-to-text: Moonshine (%s) for clear speech", Path(fast_model_dir).name)
            except Exception as exc:
                log.warning("Moonshine unavailable (%s); using Whisper only", exc)
        self.gpu: GpuWhisper | None = None
        g = gpu or {}
        if g.get("enabled") and cuda_ready():
            self.gpu = GpuWhisper(g.get("model") or model, g.get("compute_type", "float16"),
                                  float(g.get("idle_min", 10)) * 60, gpu_allowed)
            log.info("Whisper on the GPU when it's free (%s, loaded while you talk)", self.gpu.model_name)
        self.last_device = "cpu"

    def warm(self):
        """She started listening: get the GPU copy ready while you talk (no wait)."""
        if self.gpu is not None:
            self.gpu.warm()

    def release_gpu(self):
        if self.gpu is not None:
            self.gpu.release("another app needs the GPU")

    def whisper(self, audio: np.ndarray, prompt: str | None = None) -> str:
        """`prompt` overrides the command vocabulary hint (notes pass the topic + recent text)."""
        model = self.gpu.ready() if self.gpu is not None else None
        if model is not None:
            try:
                text = self._run(model, audio, prompt)
                self.last_device = "gpu"
                return text
            except Exception as exc:           # out of VRAM, driver reset: the CPU copy takes over
                log.warning("Whisper on the GPU failed (%s); using the CPU", exc)
                self.gpu.release("failed")
        self.last_device = "cpu"
        return self._run(self.model, audio, prompt)

    def _run(self, model, audio: np.ndarray, prompt: str | None) -> str:
        segments, _ = model.transcribe(
            audio,
            language="en",
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
            without_timestamps=True,
            initial_prompt=prompt if prompt is not None else self.prompt,
        )
        return " ".join(s.text.strip() for s in segments).strip()

    def prompt_now(self) -> str | None:
        """The command vocabulary + the conversation's last exchange. Whisper keeps the END of a long
        prompt, so the chat goes last and is capped."""
        extra = ""
        if getattr(self, "context", None) is not None:
            try:
                extra = (self.context() or "").strip()
            except Exception:
                extra = ""
        if not extra:
            return getattr(self, "prompt", None)
        return f"{getattr(self, 'prompt', None) or ''} {extra[-400:]}".strip()

    def transcribe(self, audio: np.ndarray) -> str:
        start = time.perf_counter()
        snr = snr_db(audio)
        engine, text = "whisper", ""
        if self.fast is not None and snr >= self.fast_min_snr_db and self.prompt_now() == getattr(self, "prompt", None):
            engine, text = "moonshine", self.fast.transcribe(audio)       # (not mid-chat: it can't take the hint)
        if not text:
            engine, text = "whisper", self.whisper(audio, self.prompt_now())
        if engine == "whisper":
            engine += f" {getattr(self, 'last_device', 'cpu')}"
        log.info("heard (%s, %.1f dB, %.2fs): %r", engine, snr, time.perf_counter() - start, text)
        return text
