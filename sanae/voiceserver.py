"""Her expressive voice: Qwen3-TTS 0.6B (faster-qwen3-tts) in its own process and venv (.venv-voice).

Run by Sanae (sanae/qwenvoice.py) as a child process, by file path, so it imports nothing from Sanae:
    .venv-voice/Scripts/python.exe sanae/voiceserver.py --port 8766 --parent <pid>

127.0.0.1 only. One request at a time (the GPU does one line at a time anyway).
  GET  /ping            -> {"ready": bool}
  POST /say  (JSON)     -> audio/wav (24 kHz mono 16-bit)
       {"text": ..., "ref": <wav path>, "ref_text": ..., "temperature": 0.7}
  POST /quit            -> exits (unloading = ending the process: every byte of GPU memory comes back)

The 0.6B copies the delivery of `ref`: an acted clip in her voice, recorded once by the 1.7B voice
designer (scripts/make_voice.py), so the pace, softness and energy follow her emotion.
It also ends itself when Sanae's process goes away, so it never sits on the GPU alone.
"""
from __future__ import annotations

import argparse
import ctypes
import io
import json
import os
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {"ready": False, "model": None, "error": ""}
LOCK = threading.Lock()


def log(msg: str):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def wav_bytes(audio, sr: int) -> bytes:
    import numpy as np

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def generate(text: str, ref: str, ref_text: str, temperature: float):
    import numpy as np

    model = STATE["model"]
    parts, sr = [], 24000
    for chunk, sr, _ in model.generate_voice_clone_streaming(text=text, language="English", ref_audio=ref,
                                                             ref_text=ref_text, temperature=temperature, chunk_size=8):
        parts.append(np.asarray(chunk, np.float32).squeeze())
    return (np.concatenate(parts) if parts else np.zeros(0, np.float32)), sr


def load(model_name: str, warm_ref: str, warm_text: str):
    try:
        t0 = time.time()
        from faster_qwen3_tts import FasterQwen3TTS

        t = time.time()
        STATE["model"] = FasterQwen3TTS.from_pretrained(model_name)
        t1 = time.time()
        # Capture the CUDA graphs with a short simulated prompt first (they don't depend on its length):
        # left to the first line, the library warms up with the whole reference prompt, 12 s vs 2 s here
        warmup = getattr(STATE["model"], "warmup", None)
        if warmup is not None:
            warmup(100)
        if warm_ref and os.path.exists(warm_ref):
            generate("Okay.", warm_ref, warm_text, 0.7)          # the first line captures the CUDA graphs
        STATE["ready"] = True
        log(f"ready ({model_name}, {time.time() - t:.1f} s: import {t - t0:.1f} s, weights {t1 - t:.1f} s, "
            f"warm-up {time.time() - t1:.1f} s)")
    except Exception as exc:                                     # the client falls back to Piper
        STATE["error"] = f"{type(exc).__name__}: {exc}"
        log(f"load failed: {STATE['error']}")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):                                # quiet: lines can be personal
        pass

    def _send(self, code: int, body: bytes, kind: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/ping":
            self._send(200, json.dumps({"ready": STATE["ready"], "error": STATE["error"]}).encode())
        else:
            self._send(404, b"{}")

    def do_POST(self):
        if self.path == "/quit":
            self._send(200, b"{}")
            threading.Thread(target=lambda: (time.sleep(0.2), os._exit(0)), daemon=True).start()
            return
        if self.path != "/say":
            self._send(404, b"{}")
            return
        if not STATE["ready"]:
            self._send(503, json.dumps({"error": STATE["error"] or "loading"}).encode())
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            text = str(body.get("text") or "").strip()[:600]
            if not text:
                self._send(400, b'{"error": "nothing to say"}')
                return
            with LOCK:
                audio, sr = generate(text, str(body["ref"]), str(body.get("ref_text") or ""),
                                     float(body.get("temperature") or 0.7))
            self._send(200, wav_bytes(audio, sr), "audio/wav")
        except Exception as exc:
            log(f"say failed: {type(exc).__name__}: {exc}")
            self._send(500, json.dumps({"error": str(exc)[:200]}).encode())


def watch_parent(pid: int):
    """End with Sanae: wait on her process handle, then exit."""
    if not pid:
        return
    if os.name == "nt":
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x00100000, False, pid)                # SYNCHRONIZE
        if not h:
            os._exit(0)
        k.WaitForSingleObject(h, 0xFFFFFFFF)
        os._exit(0)
    while True:
        try:
            os.kill(pid, 0)
        except OSError:
            os._exit(0)
        time.sleep(2)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--model", default="Qwen/Qwen3-TTS-12Hz-0.6B-Base")
    p.add_argument("--parent", type=int, default=0)
    p.add_argument("--warm-ref", default="")
    p.add_argument("--warm-text", default="")
    a = p.parse_args(argv)
    threading.Thread(target=watch_parent, args=(a.parent,), daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    threading.Thread(target=load, args=(a.model, a.warm_ref, a.warm_text), daemon=True).start()
    log(f"listening on 127.0.0.1:{a.port}")
    server.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
