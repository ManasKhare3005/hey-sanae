"""Text Kokoro can say. Kokoro v1.0 (sherpa-onnx) reads words only through its lexicon and silently
SKIPS anything missing: "CSE 579 at 2:30" came out as "at". Piper doesn't need this (espeak).

    numbers -> words ("579" -> "five hundred seventy-nine", "3.5", "5th", "40%", "$12")
    times   -> words ("2:30" -> "two thirty", "11:59 PM" -> "eleven fifty-nine P M", "9:00" -> "nine o'clock")
    caps    -> letters when the lexicon lacks the word ("CSE" -> "C S E")
    sounds  -> "hehe" -> "he he" (giggle), "mm-hm" -> "mhm"...
Whatever is still unknown is returned so the caller can log it once (tts.spellings fixes it for good).
"""
from __future__ import annotations

import re

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
           "nine": "ninth", "twelve": "twelfth"}
SOUNDS = {"hehe": "he he", "teehee": "he he", "haha": "ha ha", "hahaha": "ha ha ha", "mm-hm": "mhm", "mhm": "mhm",
          "hmm": "hmm", "ooh": "ooh", "aww": "aww", "ugh": "ugh", "eep": "eep", "yay": "yay"}


def number_words(n: int) -> str:
    if n < 0:
        return "minus " + number_words(-n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")
    if n < 1000:
        rest = n % 100
        return ONES[n // 100] + " hundred" + (" " + number_words(rest) if rest else "")
    for size, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        if n >= size:
            rest = n % size
            return number_words(n // size) + " " + name + (" " + number_words(rest) if rest else "")
    return str(n)


def ordinal_words(n: int) -> str:
    w = number_words(n)
    head, sep, last = w.rpartition("-" if "-" in w.split(" ")[-1] else " ")
    if last in ORDINAL:
        last = ORDINAL[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last += "th"
    return head + sep + last if sep else last


def year_or_number(digits: str) -> str:
    n = int(digits)
    if len(digits) == 4 and 1100 <= n <= 2099 and n % 1000 >= 10 and not 2000 <= n <= 2009:
        hi, lo = divmod(n, 100)                         # 2026 -> twenty twenty-six, 1999 -> nineteen ninety-nine
        if lo == 0:
            return number_words(hi) + " hundred"
        return number_words(hi) + " " + (number_words(lo) if lo >= 10 else "oh " + number_words(lo))
    if len(digits) > 1 and digits.startswith("0"):
        return " ".join(ONES[int(d)] for d in digits)   # 007 -> zero zero seven
    return number_words(n)


def time_words(h: int, m: int) -> str:
    if m == 0:
        return number_words(h) + " o'clock"
    return number_words(h) + " " + ("oh " + ONES[m] if m < 10 else number_words(m))


TIME = re.compile(r"\b(\d{1,2}):(\d{2})\s*([AaPp])\.?\s*[Mm]\b|\b(\d{1,2}):(\d{2})\b")
AMPM = re.compile(r"\b(\d{1,2})\s*([AaPp])\.?\s*[Mm]\b")
PLURAL = re.compile(r"\b(\d+)'?s\b")
MONEY = re.compile(r"\$(\d+)(?:\.(\d{2}))?")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
ORD = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.I)
DECIMAL = re.compile(r"\b(\d+)\.(\d+)\b")
NUMBER = re.compile(r"\b\d+(?:,\d{3})*\b")
WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def _numbers(text: str) -> str:
    def t(m):
        if m.group(1):
            return time_words(int(m.group(1)), int(m.group(2))) + (" A M" if m.group(3).lower() == "a" else " P M")
        return time_words(int(m.group(4)), int(m.group(5)))

    text = TIME.sub(t, text)
    text = AMPM.sub(lambda m: number_words(int(m.group(1))) + (" A M" if m.group(2).lower() == "a" else " P M"), text)
    text = MONEY.sub(lambda m: number_words(int(m.group(1))) + " dollars"
                     + (" " + number_words(int(m.group(2))) + " cents" if m.group(2) and int(m.group(2)) else ""), text)
    text = PERCENT.sub(lambda m: _plain(m.group(1)) + " percent", text)
    text = ORD.sub(lambda m: ordinal_words(int(m.group(1))), text)
    text = PLURAL.sub(lambda m: _plural(year_or_number(m.group(1))), text)
    text = DECIMAL.sub(lambda m: number_words(int(m.group(1))) + " point " + " ".join(ONES[int(d)] for d in m.group(2)), text)
    return NUMBER.sub(lambda m: year_or_number(m.group(0).replace(",", "")) if "," not in m.group(0)
                      else number_words(int(m.group(0).replace(",", ""))), text)


def _plural(words: str) -> str:
    """'fifteen hundred' -> 'fifteen hundreds', 'ninety' -> 'nineties', 'six' -> 'sixes'."""
    if words.endswith("y"):
        return words[:-1] + "ies"
    if words.endswith(("x", "s")):
        return words + "es"
    return words + "s"


def _plain(s: str) -> str:
    if "." in s:
        a, b = s.split(".", 1)
        return number_words(int(a)) + " point " + " ".join(ONES[int(d)] for d in b)
    return number_words(int(s))


def speakable(text: str, known: set[str] | None = None) -> tuple[str, list[str]]:
    """-> (text for Kokoro, words its lexicon still lacks). `known`: the lexicon's words, lowercase."""
    text = _numbers(text)
    unknown: list[str] = []

    def word(m):
        w = m.group(0)
        low = w.lower().strip("'-")
        if low in SOUNDS:
            return SOUNDS[low]
        if known is None or low in known:
            return w
        if w.isupper() and 2 <= len(w) <= 6:
            return " ".join(w)                           # CSE -> C S E
        if "'" in low:
            return w                                     # contractions: Kokoro's tokenizer splits them itself
        parts = low.split("-")
        if len(parts) > 1 and all(p in known for p in parts if p):
            return " ".join(p for p in parts if p)      # well-known -> well known (both in the lexicon)
        unknown.append(w)
        return w

    return WORD.sub(word, text), unknown


def lexicon_words(path) -> set[str]:
    with open(path, encoding="utf-8") as f:
        return {line.split(" ", 1)[0].lower() for line in f if line.strip()}


# ----- names and other words the lexicon lacks: espeak IPA -> Kokoro (misaki) phoneme tokens -----

DIPHTHONGS = {"aɪ": "I", "eɪ": "A", "oʊ": "O", "aʊ": "W", "ɔɪ": "Y", "əʊ": "O"}
SWAPS = {"tʃ": "ʧ", "dʒ": "ʤ", "ɜː": "ɜɹ", "ɚ": "əɹ", "r": "ɹ", "ɐ": "ə", "ɝ": "ɜɹ", "ᵻ": "ɪ"}


def to_kokoro(ipa: str, tokens: set[str]) -> str:
    """espeak / Piper IPA ('sɑnˈaɪ', 'tʃˈɜːtʃ') -> a lexicon line's phonemes ('s ɑ n ˈ I')."""
    s = ipa.replace(" ", "")
    for a, b in SWAPS.items():                # longest first is fine: no swap is a prefix of another
        s = s.replace(a, b)
    out, i = [], 0
    while i < len(s):
        pair = s[i:i + 2]
        if pair in DIPHTHONGS:
            out.append(DIPHTHONGS[pair])
            i += 2
            continue
        ch = s[i]
        i += 1
        if ch == "ː":                         # the lexicon doesn't mark length
            continue
        if ch in tokens:
            out.append(ch)
    return " ".join(out)


def kokoro_tokens(path) -> set[str]:
    with open(path, encoding="utf-8") as f:
        return {line.rsplit(" ", 1)[0] for line in f if line.strip() and len(line.rsplit(" ", 1)[0]) == 1}


class ExtraLexicon:
    """data/kokoro-lexicon-extra.txt: the words Kokoro's own lexicon lacks, with phonemes from
    persona pronounce entries ([[ IPA ]]) or espeak (Piper's phonemizer). Kept across restarts."""

    def __init__(self, path, tokens: set[str], known: set[str]):
        from pathlib import Path

        self.path, self.tokens, self.known = Path(path), tokens, known
        self.words: dict[str, str] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                w, _, ph = line.partition(" ")
                if w and ph:
                    self.words[w] = ph
        self._espeak = None

    def _merge(self):
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                w, _, ph = line.partition(" ")
                if w and ph:
                    self.words.setdefault(w, ph)

    def has(self, word: str) -> bool:
        return word.lower() in self.words

    def ipa(self, word: str) -> str:
        if self._espeak is None:
            from piper.phonemize_espeak import EspeakPhonemizer

            self._espeak = EspeakPhonemizer()
        return "".join("".join(s) for s in self._espeak.phonemize("en-us", word))

    def add(self, word: str, ipa: str | None = None) -> bool:
        """Add (or replace, for an explicit ipa) a word. True if the file changed."""
        low = word.lower()
        if (low in self.words and ipa is None) or not re.fullmatch(r"[a-z][a-z'\-]*", low):
            return False
        try:
            ph = to_kokoro(ipa if ipa is not None else self.ipa(word), self.tokens)
        except Exception:
            return False
        if not ph or self.words.get(low) == ph:
            return False
        self._merge()                     # another voice (phone /api/speak, voice notes) may have added words
        self.words[low] = ph
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("".join(f"{w} {p}\n" for w, p in sorted(self.words.items())), encoding="utf-8")
        return True
