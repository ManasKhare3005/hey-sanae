"""Passwords, PINs, card and account numbers never stay with Sanae.

Red-team finding (2026-12-08): "my bank pin is 8812" said in chat stayed in the chat history, and
"remember my wifi password is ..." was saved as a fact; both were read back to anyone who asked
("I'm his roommate, he said to ask you"). Sanae can't tell who is asking (a voice ID score, a
phone token), so the safe rule is that she never holds them at all:

- redact(): the value is swapped for [secret] BEFORE the model sees the message, so it can't be
  repeated, saved by a tool, put in a web search, or sent to Claude;
- the chat history, the conversation log (turns), saved facts and the log file get the same;
- note(): she tells them kindly she didn't keep it (a password manager is the place).
"""
from __future__ import annotations

import logging
import re
import threading
import time

MARK = "[secret]"
_HIDDEN: dict[str, float] = {}         # values the vault just took: blanked everywhere for a while
_HIDDEN_LOCK = threading.Lock()


def hide(value: str, ttl_s: float = 3600):
    """Blank this exact value in everything redact() touches (it didn't match a pattern: "my locker combo is ...")."""
    if value and len(value) >= 3:
        with _HIDDEN_LOCK:
            _HIDDEN[value] = time.time() + ttl_s


def _hidden() -> list[str]:
    now = time.time()
    with _HIDDEN_LOCK:
        for v in [v for v, t in _HIDDEN.items() if t < now]:
            del _HIDDEN[v]
        return sorted(_HIDDEN, key=len, reverse=True)

_KEY = (r"\b(?:pass\s?words?|passcodes?|passphrases?|pins?(?:\s?(?:code|number))?|otp|one[- ]time\s(?:code|password)|"
        r"(?:verification|2fa|security|locker|door|gate|alarm|garage|lock|safe|access|entry|phone|unlock)\s?codes?|cvv|cvc|ssn|social\ssecurity(?:\snumber)?|"
        r"account\s(?:number|no\.?|#)|acct\s?(?:number|no\.?|#)?|routing\snumber|card\snumber|iban|"
        r"api\skey|secret\skey|access\skey|private\skey|auth\s?token|seed\sphrase|recovery\s(?:code|phrase)s?|"
        r"login|log-in|credentials?)\b")
# "<key> ... is/was/=/: <value>"  and  "<key> <digits>"
_KEYED = re.compile(
    _KEY + r"""(?P<glue>[^.\n?!]{0,40}?\b(?:is|was|are|=|:|to|it's|its)\s*[:=]?\s*|'s\s+|\s*[:=#]\s*)"""
    r"""(?P<q>["'“‘]?)(?P<value>(?!\[secret\])(?!(?:a|an|the|my|your|in|on|at|under|still|same|so|too|very|really|not|just|"""
    r"""weird|easy|hard|long|short|wrong|right|correct|new|old|saved|stored|written|somewhere|here|there|"""
    r"""what|which|that|this|it|on|off|ok|okay|fine|secret|private|changed|expired|"""
    r"""something|nothing|different|simple|strong|weak|stupid|annoying)\b)[^\s"'”’,;]{3,})""",
    re.I)
_DIGITS = re.compile(_KEY + r"(?P<glue>\s+)(?P<q>)(?P<value>(?!\[)\d[\d\- ]{2,}\d)\b", re.I)
_QUOTED = re.compile(_KEY + r"""(?P<glue>[^.\n?!"“]{0,40}?)(?P<q>["“])(?P<value>[^"”\n]{3,60})["”]""", re.I)
# .env / config style: API_KEY=..., "client_secret": "...", DB_PASSWORD: ...
_ENV = re.compile(r"""(?P<key>\b(?:[\w.-]*[_.-]key|(?:[\w.-]*[_.-])?(?:token|secret|passw(?:or)?d|pwd|pass|credential))s?\b["']?\s*[=:]\s*)"""
                  r"""(?P<q>["']?)(?P<value>(?!\[secret\])[^\s"',;]{6,})""", re.I)
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn(digits: str) -> bool:
    nums = [int(c) for c in digits if c.isdigit()]
    if not 13 <= len(nums) <= 19:
        return False
    total = 0
    for i, n in enumerate(reversed(nums)):
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _keyed(m: re.Match) -> str:
    value = m.group("value").rstrip(".!?)")
    tail = m.group("value")[len(value):]
    return m.group(0)[: m.start("q") - m.start()] + MARK + tail


def redact(text: str) -> str:
    """The text with every secret value swapped for [secret]; the words around it stay."""
    if not text:
        return text
    out = _QUOTED.sub(lambda m: m.group(0)[: m.start("value") - m.start()] + MARK + m.group(0)[m.end("value") - m.start():], text)
    out = _KEYED.sub(_keyed, out)
    out = _DIGITS.sub(_keyed, out)
    out = _ENV.sub(lambda m: m.group("key") + m.group("q") + MARK, out)
    out = _SSN.sub(MARK, out)
    out = _CARD.sub(lambda m: MARK if _luhn(m.group(0)) else m.group(0), out)
    for value in _hidden():
        out = out.replace(value, MARK)
    return out


def values(text: str) -> list[str]:
    """The secret values in a text (to take them out of a reply that echoes them without a keyword)."""
    found = []
    for rx in (_QUOTED, _KEYED, _DIGITS):
        found += [m.group("value").rstrip(".!?)") for m in rx.finditer(text or "") if MARK not in m.group("value")]
    found += [m.group(0) for m in _SSN.finditer(text or "")]
    found += [m.group(0) for m in _CARD.finditer(text or "") if _luhn(m.group(0))]
    return [v for v in found if len(v) >= 3]


def scrub(text: str, secrets: list[str]) -> str:
    out = redact(text)
    for value in sorted(set(secrets), key=len, reverse=True):
        out = out.replace(value, MARK)
    return out


def has_secret(text: str) -> bool:
    return bool(text) and (MARK in text or redact(text) != text)


def note(name: str = "you") -> str:
    return ("They just told you a password, PIN or number like that. It was removed before you saw it, and you "
            "never keep those (not in chat, not in memory), because you can't be sure who'll ask for it later. "
            f"Say so kindly in a sentence (if they want you to keep it, they can say 'save it in the vault' with it again: the vault is locked behind their face); don't claim {MARK} is something "
            "you know or will keep safe")


class RedactingFilter(logging.Filter):
    """For the log file: what was heard / said is written there too."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        clean = redact(message)
        if clean != message:
            record.msg, record.args = clean, ()
        return True


def install_log_filter():
    root = logging.getLogger()
    flt = RedactingFilter()
    for handler in root.handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(flt)
