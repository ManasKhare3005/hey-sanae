"""Record her acted clips once with the 1.7B Qwen3-TTS voice designer (run with .venv-voice's python).

The everyday 0.6B voice copies these: one clip per emotion (pace, softness, energy) plus real laughs.
Existing files are kept (the ones picked by ear stay); --redo records everything again.
    .venv-voice\\Scripts\\python scripts\\make_voice.py [--out models/voice/sanae] [--redo]
"""
import argparse
import json
import wave
from pathlib import Path

import numpy as np

# Her voice, described (the designer invents the voice from this)
# Pinned tight: a loose description gave each mood a different woman (speaker similarity to neutral
# 0.28-0.65, pitch 205-327 Hz). Manas likes the mature one: so a fixed, mature woman in every mood.
VOICE = ("The same woman every time: about 26 years old, a mature, warm, smooth voice, low-to-medium pitch, "
         "relaxed and confident, natural and conversational, a little teasing, American English. "
         "Never childish, squeaky, girlish or high-pitched.")
# emotion tag -> (how she says it, what she says). The words carry the acting the 0.6B should copy.
MOODS = {
    "neutral": ("calm, warm and relaxed, unhurried, with natural pauses",
                "Mm, okay, so here's the thing. When you're tired, everything feels bigger than it is. Let's just take it one step at a time, alright?"),
    "happy": ("teasing and playful, a little smug, drawing words out, taking her time",
              "Ohhh, really? You cleaned your whole desk? Wow. I should mark today on the calendar... Who are you, and what did you do with my friend?"),
    "sad": ("soft, gentle and caring, quiet and slow, with pauses",
            "Hey... it's okay. You don't have to figure it all out tonight. I'm not going anywhere, alright? Just... breathe with me for a second."),
    "surprised": ("excited and delighted, bright and warm, but in her normal voice",
                  "Wait, wait, wait... you got the internship?! Oh my gosh, that's incredible! I'm so proud of you, seriously, this is huge!"),
    "sleepy": ("sleepy and drowsy, yawning, very slow, stretching her words",
               "Mmmmm... I can barely keep my eyes open... Five more minutes, okaaay? Then we'll... we'll call it a night."),
    "laugh": ("bursting out laughing, amused, laughing through the words",
              "Hahaha, wait, you walked into the glass door? In front of everyone? Oh no, hahaha, I can't breathe, that's amazing."),
    "shy": ("shy and flustered, a little embarrassed, soft and hesitant",
            "W-wait, you think so? Um... that's really sweet of you. Okay, stop, you're making me all flustered now..."),
    "thinking": ("thoughtful and curious, musing out loud, unhurried",
                 "Hmm... okay, let me think. If the train leaves at six and you need twenty minutes to get there... yeah, I think that works."),
}
SOUNDS = {
    "giggle": ("Hehehe...", "giggling softly, a short, cute, breathy giggle"),
    "laugh": ("Hahaha!", "laughing out loud, a short, warm, genuine laugh"),
}
SR = 24000


def save(path: Path, audio: np.ndarray):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def trim(a: np.ndarray, floor_db: float = -40) -> np.ndarray:
    f = int(SR * .02)
    frames = [np.sqrt(np.mean(a[i:i + f] ** 2)) + 1e-9 for i in range(0, len(a) - f, f)]
    if not frames:
        return a
    peak = max(frames)
    loud = [i for i, r in enumerate(frames) if 20 * np.log10(r / peak) > floor_db]
    return a[max(0, (loud[0] - 2) * f):min(len(a), (loud[-1] + 3) * f)] if loud else a


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="models/voice/sanae")
    p.add_argument("--redo", action="store_true")
    p.add_argument("--takes", type=int, default=0,
                   help="record N takes of each mood into <out>/takes for scripts/pick_voice.py (nothing replaced)")
    p.add_argument("--only", nargs="*", help="moods to record (default: all)")
    a = p.parse_args()
    out = Path(a.out)
    (out / "sounds").mkdir(parents=True, exist_ok=True)
    texts_path = out / "texts.json"
    texts = json.loads(texts_path.read_text(encoding="utf-8")) if texts_path.exists() else {}
    todo = [m for m in MOODS if a.redo or a.takes or not (out / f"{m}.wav").exists()]
    todo_s = [s for s in SOUNDS if a.redo or not (out / "sounds" / f"{s}.wav").exists()] if not a.takes else []
    if a.only:
        todo = [m for m in todo if m in a.only]
    if todo or todo_s:
        from faster_qwen3_tts import FasterQwen3TTS

        model = FasterQwen3TTS.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign")

        def design(text, how):
            return np.concatenate([np.asarray(c, np.float32).squeeze() for c, _, _ in model.generate_voice_design_streaming(
                text=text, language="English", instruct=f"{VOICE} {how}", chunk_size=8)])

        if a.takes:
            (out / "takes").mkdir(exist_ok=True)
            for mood in todo:
                how, text = MOODS[mood]
                for i in range(a.takes):
                    save(out / "takes" / f"{mood}_{i}.wav", design(text, f"Speak {how}."))
                print("recorded", a.takes, "takes of", mood, flush=True)
            return
        for mood in todo:
            how, text = MOODS[mood]
            save(out / f"{mood}.wav", design(text, f"Speak {how}."))
            texts[mood] = text
            print("recorded", mood)
        for name in todo_s:
            text, how = SOUNDS[name]
            save(out / "sounds" / f"{name}.wav", trim(design(text, f"She is {how}.")))
            print("recorded sound", name)
    for mood, (_, text) in MOODS.items():
        texts.setdefault(mood, text)
    texts_path.write_text(json.dumps(texts, indent=1), encoding="utf-8")
    print("her voice clips are in", out)


if __name__ == "__main__":
    main()
