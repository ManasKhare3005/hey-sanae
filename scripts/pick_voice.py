"""Keep the take of each mood that sounds most like her core voice (same woman, different mood).

After `make_voice.py --takes N`: scores every take in <out>/takes with the voice ID model (ERes2Net
speaker similarity to the most central neutral take) and copies the best one over <mood>.wav. Run with the main .venv:
    .venv\\Scripts\\python scripts\\pick_voice.py [--out models/voice/sanae] [--dry]
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sanae.qwenvoice import read_wav  # noqa: E402
from sanae.voiceid import VoiceID  # noqa: E402


def load16(path: Path) -> np.ndarray:
    return resample_poly(read_wav(path.read_bytes()), 2, 3).astype(np.float32)      # 24 kHz -> 16 kHz


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="models/voice/sanae")
    p.add_argument("--dry", action="store_true", help="only print the scores")
    a = p.parse_args()
    out = Path(a.out)
    vid = VoiceID()
    takes: dict[str, list[tuple[np.ndarray, Path]]] = {}
    for path in sorted((out / "takes").glob("*_*.wav")):
        takes.setdefault(re.sub(r"_\d+$", "", path.stem), []).append((vid.embed(load16(path)), path))
    if "neutral" in takes:      # her core voice: the neutral take most like all the others (the middle of the set)
        every = [e for group in takes.values() for e, _ in group]
        ref = max(takes["neutral"], key=lambda t: sum(similarity(t[0], e) for e in every))[0]
    else:
        ref = vid.embed(load16(out / "neutral.wav"))
    for mood, group in takes.items():
        scored = sorted(((similarity(e, ref), p) for e, p in group), reverse=True)
        best, path = scored[0]
        print(f"{mood:10s} picked {best:.2f}  takes {' '.join(f'{s:.2f}' for s, _ in scored)}")
        if not a.dry:
            shutil.copyfile(path, out / f"{mood}.wav")
    if not a.dry:
        print("kept the take of each mood closest to her core voice; clear data/voice-cache so old lines go")


if __name__ == "__main__":
    main()
