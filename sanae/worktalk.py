"""Not everything is about work: she stops circling back to assessments, mockups and projects.

Her memory of what the user is up to (chat summary, diary, follow-ups, "pick the last chat back up")
is mostly work, so every opener and reply drifted there, even after "I don't have any assessment
right now" (2026-12-17: "you look cute" -> "Which company's assessment are you tackling next?").

- In a chat: once she has brought work up (in her replies or openers of the last half hour) and the
  user is talking about something else, the request says to stay on what they said.
- "I don't have any assessment" / "stop asking about work": work is off for the rest of the day
  (kv "worktalk"), in replies and in her openers.
- Openers: once one of today's openers touched work, the next ones pick something else.
The user bringing work up themselves always wins: then no note at all.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from typing import Callable

WORK = re.compile(
    r"\b(assessments?|interviews?|mock-?ups?|deadlines?|projects?|exams?|midterms?|finals|quiz(?:zes)?|"
    r"assignments?|homework|stud(?:y|ying|ies)|prep(?:ping)?|leetcode|coding|shifts?|jobs?|work(?:ing|s)?|"
    r"reviews?|meetings?|semester|classes|feedback|deliverables?|resume|internships?|applications?|"
    r"recruiters?|offers?|bending spoons)\b", re.I)
# "I don't have any assessment", "no work today", "not doing any interviews", "stop asking about work"
DENY = re.compile(
    r"\b(?:don'?t|do not|didn'?t|haven'?t|ain'?t)\s+(?:have|got|get)\s+(?:any|an?|no)\b|"
    r"\bno\s+(?:more\s+)?\w+(?:\s+\w+)?\s+(?:today|right now|now|this week)\b|"
    r"\bnot\s+(?:doing|working on|having)\s+(?:any|an?)\b|\bthere'?s\s+no\b|\bnothing\s+(?:like that|today|right now)\b", re.I)
STOP = re.compile(r"\b(?:stop|quit|enough)\s+(?:asking|talking|going on)\s+about\b|\bdon'?t\s+(?:ask|talk)\s+(?:me\s+)?about\b", re.I)

NOTE_DROP = ("They just told you there's none of that: drop work, assessments, projects and study for the rest of "
             "today. Take it lightly and talk about something else")
NOTE_OFF = ("Earlier today they said there's no work or assessment going on: don't bring up work, assessments, "
            "projects or study")
NOTE_ALREADY = ("You've already brought up their work in this chat and they're talking about something else now: "
                "stay on what they said. No questions about work, assessments, projects or study")
OPENER_ALREADY = ("You've already asked about their work today: pick something else entirely, nothing about work, "
                  "assessments, projects or study.")
OPENER_OFF = "They said earlier today there's no work going on: nothing about work, assessments, projects or study."


def about_work(text: str) -> bool:
    return bool(WORK.search(text or ""))


def denies_work(text: str) -> bool:
    t = text or ""
    return bool(STOP.search(t) and (about_work(t) or "that" in t.lower())) or bool(DENY.search(t) and about_work(t))


class WorkTalk:
    def __init__(self, memory=None, clock: Callable[[], float] = time.time):
        self.memory = memory
        self.clock = clock
        self._off = ""                                     # day work talk was turned off (kept in kv too)

    def _today(self) -> str:
        return (dt.datetime.fromtimestamp(self.clock()) - dt.timedelta(hours=4)).date().isoformat()   # day = 4 AM to 4 AM

    def off_today(self) -> bool:
        day = self._off
        if not day and self.memory is not None:
            try:
                raw = self.memory.get("worktalk")
                day = (json.loads(raw) if raw else {}).get("off", "")
            except Exception:
                day = ""
        return day == self._today()

    def _turn_off(self):
        self._off = self._today()
        if self.memory is not None:
            try:
                self.memory.set("worktalk", json.dumps({"off": self._off}))
            except Exception:
                pass

    def note(self, user_text: str, her_recent: list[str]) -> str | None:
        """A note for this request, or None (always None when they bring work up themselves)."""
        if denies_work(user_text):
            self._turn_off()
            return NOTE_DROP
        if about_work(user_text):
            return None
        if self.off_today():
            return NOTE_OFF
        if any(about_work(line) for line in her_recent):
            return NOTE_ALREADY
        return None

    def opener_note(self, openers_today: list[str]) -> str | None:
        if self.off_today():
            return OPENER_OFF
        if any(about_work(line) for line in openers_today):
            return OPENER_ALREADY
        return None
