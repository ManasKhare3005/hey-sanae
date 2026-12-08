"""Whisper on the GPU: loaded while you talk, put away when idle or when another app needs the GPU."""
import time

import numpy as np

from sanae.stt import GpuWhisper, SpeechToText


class FakeModel:
    def __init__(self, text="gpu words", fail=False):
        self.text, self.fail, self.calls = text, fail, 0

    def transcribe(self, audio, **kw):
        self.calls += 1
        if self.fail:
            raise RuntimeError("CUDA out of memory")

        class Seg:
            text = self.text
        return [Seg()], None


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        time.sleep(0.01)
    return cond()


def stt_with(gpu: GpuWhisper | None) -> SpeechToText:
    s = SpeechToText.__new__(SpeechToText)            # skip loading the real CPU Whisper
    s.model, s.fast, s.prompt, s.fast_min_snr_db = FakeModel("cpu words"), None, None, 12.0
    s.gpu, s.last_device = gpu, "cpu"
    return s


def test_cpu_answers_until_the_gpu_copy_is_loaded_then_the_gpu_does():
    gpu = GpuWhisper("small.en", loader=lambda: FakeModel("gpu words"))
    s = stt_with(gpu)
    audio = np.zeros(16000, np.float32)
    assert s.whisper(audio) == "cpu words" and s.last_device == "cpu"      # not warmed yet
    s.warm()
    assert wait_for(lambda: gpu.model is not None)
    assert s.whisper(audio) == "gpu words" and s.last_device == "gpu"


def test_nothing_loads_while_another_app_has_the_gpu_and_a_loaded_copy_is_dropped():
    busy = {"on": True}
    gpu = GpuWhisper("small.en", allowed=lambda: not busy["on"], loader=lambda: FakeModel())
    gpu.warm()
    time.sleep(0.05)
    assert gpu.model is None
    busy["on"] = False
    gpu.warm()
    assert wait_for(lambda: gpu.model is not None)
    busy["on"] = True                                    # a game starts
    assert gpu.ready() is None and gpu.model is None


def test_a_gpu_failure_falls_back_to_the_cpu_and_drops_the_gpu_copy():
    gpu = GpuWhisper("small.en", loader=lambda: FakeModel(fail=True))
    s = stt_with(gpu)
    s.warm()
    assert wait_for(lambda: gpu.model is not None)
    assert s.whisper(np.zeros(16000, np.float32)) == "cpu words" and gpu.model is None


def test_idle_copy_is_released():
    gpu = GpuWhisper("small.en", idle_s=600, loader=lambda: FakeModel())
    gpu.warm()
    assert wait_for(lambda: gpu.model is not None)
    assert gpu.check_idle() is False and gpu.model is not None    # just used
    gpu.last_used -= 601
    assert gpu.check_idle() is True and gpu.model is None


def test_release_gpu_is_safe_without_a_gpu():
    s = stt_with(None)
    s.warm()
    s.release_gpu()
    assert s.whisper(np.zeros(16000, np.float32)) == "cpu words"
