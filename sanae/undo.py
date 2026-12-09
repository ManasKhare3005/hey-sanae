"""Undo for her quick deletes: "undo that" / "put it back" within 15 minutes.

Single deletes (cancel a reminder, take something off the todo or grocery list) still happen at
once: a question every time would slow everyday use. Wiping a whole list asks first. Either way the
last few deletes can be brought back.
"""
from __future__ import annotations

import re
import threading
import time

KEEP_S = 15 * 60
KEEP_N = 5

UNDO = re.compile(
    r"^\s*(?:hey,? )?(?:oops,? |wait,? |no,? )*(?:undo(?: that| it| the last (?:one|thing))?|put (?:it|that|them) back|"
    r"bring (?:it|that|them) back|i didn'?t mean (?:that|to)|restore (?:it|that|them))\b[\s.!]*(?:please)?[\s.!]*$", re.I)


class Undo:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.items: list[tuple[float, str, callable]] = []

    def push(self, label: str, restore):
        with self.lock:
            self.items = [i for i in self.items if self.clock() - i[0] < KEEP_S][-(KEEP_N - 1):]
            self.items.append((self.clock(), label, restore))

    def pop(self) -> str:
        with self.lock:
            while self.items:
                at, label, restore = self.items.pop()
                if self.clock() - at < KEEP_S:
                    break
            else:
                return "There's nothing I removed in the last few minutes to bring back."
        try:
            restore()
        except Exception as exc:
            return f"Error: couldn't bring it back ({exc})."
        return f"Put it back: {label}."


def undo_of(ctx) -> Undo:
    u = getattr(ctx, "undo", None)
    if u is None:
        u = Undo()
        try:
            ctx.undo = u
        except Exception:
            pass
    return u
