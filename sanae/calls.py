"""She calls you: "call me at 8:30", "call me in 20 minutes to check on the laundry".

At the time, a "ring" event goes to the phone, which rings like a real call (Android's own
calling screen: lock screen, earbuds, Bluetooth). Pick up and it's a live call (livecall.py)
that opens with why she's calling. Missed or declined calls stay quiet: one ring of 45 s, no
second try, nothing said later. Planned calls are kept in kv "calls:list".
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time
import uuid

from .part import Part

log = logging.getLogger(__name__)
RING_S = 45                     # how long the phone rings
LATE_S = 600                    # the laptop was off at the time: more than 10 min late = skip it
KEEP = 20

CALL_ME = re.compile(
    r"\b(?:call|ring|phone) me(?: back)?\s+(?P<when>(?:at|in|around|tomorrow|tonight|this|on|after|before|later|"
    r"next|first thing)\b.*?)(?:\s+(?:to|so|and|for|because|about)\s+(?P<why>.+?))?\W*$", re.I)
DONT_CALL = re.compile(r"\b(?:don'?t|do not|no need to|you don'?t have to) (?:call|ring) me\b|"
                       r"\bcancel (?:the |my |that |your )?(?:planned )?call\b", re.I)


def you_form(why: str) -> str:
    """'wake me up' -> 'wake you up': her words for what you asked."""
    swap = {"me": "you", "my": "your", "i": "you", "i'm": "you're", "myself": "yourself", "mine": "yours"}
    return re.sub(r"\b(me|my|i|i'm|myself|mine)\b", lambda m: swap[m.group(1).lower()], why.strip(), flags=re.I)


class PlannedCalls(Part):
    name = "calls"

    def __init__(self, store=None, clock=time.time):
        super().__init__(store, clock)
        self.lock = threading.Lock()
        self._stop = threading.Event()

    # ----- the list -----
    def all(self) -> list[dict]:
        return self.get("list", [])

    def _save(self, rows: list[dict]):
        self.put("list", rows[-KEEP:])

    def planned(self) -> list[dict]:
        return [c for c in self.all() if c["state"] == "planned"]

    def plan(self, when: str, why: str = "") -> str:
        from .reminders import parse_when, spoken_time

        now = self.now()
        at = parse_when(when, now) if when.strip() else None
        if at is None:
            return "When should I call? Say a time like \"at 8:30\" or \"in 20 minutes\"."
        if at <= now:
            return f"That's already passed ({spoken_time(at, now)}). When should I call instead?"
        why = re.sub(r"^(?:to|so|and|for|about)\s+", "", (why or "").strip(), flags=re.I).rstrip(".!? ")
        with self.lock:
            rows = self.all()
            rows.append({"id": uuid.uuid4().hex[:10], "at": at.isoformat(timespec="minutes"), "why": why,
                         "state": "planned"})
            self._save(rows)
        return f"Okay! I'll call you {spoken_time(at, now)}" + (f" to {you_form(why)}." if why else ".")

    def cancel(self) -> str:
        with self.lock:
            rows = self.all()
            left = [c for c in rows if c["state"] != "planned"]
            n = len(rows) - len(left)
            self._save(left)
        return "Okay, I won't call." if n else "I didn't have a call planned."

    def spoken(self) -> str:
        from .reminders import spoken_time

        p = self.planned()
        if not p:
            return "No calls planned."
        now = self.now()
        return "I'll call you " + ", and ".join(spoken_time(dt.datetime.fromisoformat(c["at"]), now) +
                                                (f" to {you_form(c['why'])}" if c["why"] else "") for c in p) + "."

    # ----- ringing -----
    def tick(self) -> list[tuple[str, dict]]:
        """Events to send now: rings that are due, and rings nobody picked up (missed)."""
        now = self.now()
        events = []
        with self.lock:
            rows = self.all()
            for c in rows:
                at = dt.datetime.fromisoformat(c["at"])
                if c["state"] == "planned" and at <= now:
                    if (now - at).total_seconds() > LATE_S:
                        c["state"] = "skipped"                    # the laptop was off then
                        continue
                    c["state"], c["rang"] = "ringing", now.isoformat(timespec="seconds")
                    events.append(("ring", {"action": "ring", "id": c["id"], "why": you_form(c["why"]),
                                            "until_ms": int((self.clock() + RING_S) * 1000)}))
                elif c["state"] == "ringing" and (now - dt.datetime.fromisoformat(c["rang"])).total_seconds() >= RING_S:
                    c["state"] = "missed"
                    events.append(("ring", {"action": "missed", "id": c["id"]}))
            if events or any(c["state"] == "skipped" for c in rows):
                self._save(rows)
        return events

    def _set(self, cid: str, state: str, only_from=("ringing",)) -> dict | None:
        with self.lock:
            rows = self.all()
            c = next((c for c in rows if c["id"] == cid and c["state"] in only_from), None)
            if c is not None:
                c["state"] = state
                self._save(rows)
            return c

    def answered(self, cid: str) -> dict | None:
        return self._set(cid, "answered")

    def declined(self, cid: str) -> dict | None:
        return self._set(cid, "declined")

    def opener(self, c: dict) -> str:
        why = you_form(c.get("why") or "")
        if why:
            return f"[happy] Hey, it's me! You asked me to call you to {why}."
        return "[happy] Hey, it's me! You asked me to call. What's up?"

    def start(self, publish, every: float = 5.0):
        def loop():
            while not self._stop.wait(every):
                try:
                    for kind, data in self.tick():
                        publish(kind, data)
                except Exception:
                    log.exception("planned calls: tick failed")

        threading.Thread(target=loop, name="planned-calls", daemon=True).start()
        return self

    def stop(self):
        self._stop.set()

    # ----- requests -----
    def route(self, user_text: str, last_reply: str = ""):
        if DONT_CALL.search(user_text):
            return ("cancel_call", {})
        m = CALL_ME.search(user_text)
        if m:
            return ("call_me", {"when": m.group("when").strip(), "why": (m.group("why") or "").strip()})
        return None
