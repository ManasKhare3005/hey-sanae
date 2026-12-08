"""Gaming together: she knows what you play on this laptop and keeps up with it like a friend would,
without getting in the way of the game (game mode unloads her models; nothing here loads one).

  - Sessions: game mode (gamemode.py + gamelib.py) tells her when a game starts and stops; each
    session is kept (table game_sessions): "how long did I play Red Dead this week?".
  - Progress, in your words: after a session of 20+ min she asks once how far you got. Your answer
    is kept per game as you said it (no model rewrites it) and comes back next time: the "have fun"
    line picks it up ("Back to Expedition 33? Still in Act 2?") and so does any chat about the game.
  - No spoilers: whenever a game comes up, the model is told where you are and to never say anything
    about the story past that, and to make nothing up about it.
  - Mid-game help ("hey Sanae, how do I beat this boss?"): she's told you're playing right now, to
    look it up and give only the practical tip in one short sentence.
"""
from __future__ import annotations

import datetime as dt
import random
import re
import time
from typing import Callable

from .initiative import Moment
from .part import Part

SCHEMA = """
CREATE TABLE IF NOT EXISTS game_sessions (
    id INTEGER PRIMARY KEY, game TEXT NOT NULL, started TEXT NOT NULL, minutes INTEGER NOT NULL);
"""
MIN_SESSION = 20                  # minutes before "how far did you get?" is worth asking
ASK_WITHIN_S = 15 * 60            # their answer to it counts as progress within this long
NOT_AN_ANSWER = re.compile(r"^\s*(no|nah|nope|not now|later|idk|i don'?t know|dunno|nothing|stop|shh+|"
                           r"leave me alone|don'?t ask)\b", re.I)
TIME_ASK = re.compile(r"\bhow (long|much|many hours)\b.{0,30}\b(play(ed|ing)?|gam(e|ed|ing)|spent on|been on)\b|"
                      r"\b(my|how much) (play ?time|game ?time|gaming time)\b", re.I)
WEEK = re.compile(r"\b(this|last|past) week\b|\bweekly\b", re.I)
TODAY = re.compile(r"\btoday\b|\btonight\b", re.I)
BACK_LINES = [
    "Back to {game}? Last time you said: {progress}. Have fun, I'll be quiet.",
    "{game} again! You were at: {progress}. Go get 'em, I'll stay out of the way.",
]


def hours_words(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    if not h:
        return f"{m} minute{'s' if m != 1 else ''}"
    hours = f"{h} hour{'s' if h != 1 else ''}"
    return hours if m < 5 else f"{hours} {m} minute{'s' if m != 1 else ''}"


class Gaming(Part):
    name = "gaming"

    def __init__(self, store=None, clock: Callable[[], float] = time.time, library: Callable[[], object] | None = None,
                 idle: Callable[[], float] = lambda: 0.0, rng=None):
        super().__init__(store, clock)
        self.library = library or (lambda: None)
        self.idle = idle
        self.rng = rng or random.Random()
        self._schema(SCHEMA)

    # ----- sessions (game mode calls these) -----
    @property
    def playing(self) -> str | None:
        cur = self.get("playing")
        return cur["game"] if cur else None

    def started(self, game: str):
        cur = self.get("playing")
        if cur and cur["game"] != game:
            self.ended(cur["game"])
        if not cur or cur["game"] != game:
            self.put("playing", {"game": game, "t": self.clock()})

    def ended(self, game: str):
        cur = self.get("playing")
        if not cur:
            return
        self.put("playing", None)
        minutes = int((self.clock() - cur["t"]) // 60)
        if minutes < 1:
            return
        start = dt.datetime.fromtimestamp(cur["t"]).isoformat(timespec="seconds")
        if self.store is not None and hasattr(self.store, "db"):
            self._exec("INSERT INTO game_sessions (game, started, minutes) VALUES (?, ?, ?)", (cur["game"], start, minutes))
        self.put("ended", {"game": cur["game"], "t": self.clock(), "minutes": minutes})

    def sessions(self, days: int = 7, game: str | None = None) -> list[dict]:
        if self.store is None or not hasattr(self.store, "db"):
            return []
        since = (self.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
        rows = self._rows("SELECT game, started, minutes FROM game_sessions WHERE started >= ? ORDER BY started DESC", (since,))
        return [r for r in rows if game is None or r["game"] == game]

    # ----- progress, in their words -----
    def progress(self, game: str) -> dict | None:
        return (self.get("progress") or {}).get(game)

    def set_progress(self, game: str, text: str):
        text = " ".join(text.split())[:160].rstrip(" .")
        if not text:
            return
        all_ = self.get("progress") or {}
        all_[game] = {"text": text, "day": self.today()}
        self.put("progress", all_)

    def start_line(self, game: str) -> str | None:
        """The "have fun" line when a game starts, if they told her where they are."""
        p = self.progress(game)
        if not p:
            return None
        from .gamemode import game_name

        return self.rng.choice(BACK_LINES).format(game=game_name(game), progress=p["text"])

    # ----- Part hooks -----
    def moments(self, now: float) -> list[Moment]:
        ended = self.get("ended")
        if not ended or self.playing or not 2 * 60 <= now - ended["t"] <= 3600 or ended["minutes"] < MIN_SESSION:
            return []
        if self.idle() > 120:
            return []
        key = f"after:{ended['game'].lower()}:{dt.datetime.fromtimestamp(ended['t']).date().isoformat()}"
        if self.done(key):
            return []
        p = self.progress(ended["game"])
        before = f" Last time they said they were at: \"{p['text']}\"." if p else ""
        return [Moment("gaming", f"{{user}} just stopped playing {ended['game']} after {hours_words(ended['minutes'])}.{before} "
                                 "You weren't watching and know nothing about what happened in it: ask, curious and light, how "
                                 "far they got or how it went. No spoilers, no made-up story details. One line.",
                       key=key, part=self.name)]

    def used(self, moment, now: float):
        super().used(moment, now)
        if moment.key.startswith("after:"):
            ended = self.get("ended") or {}
            self.put("asking", {"game": ended.get("game", ""), "t": now})

    def mentioned(self, text: str) -> str | None:
        """An installed (or played) game named in what they said."""
        low = (text or "").lower()
        lib = self.library()
        names = {g.name for g in lib.games()} if lib is not None else set()
        names |= set((self.get("progress") or {}).keys())
        for name in sorted(names, key=len, reverse=True):
            words = re.findall(r"[a-z0-9]+", name.lower())
            short = "".join(w[0] for w in words if not w.isdigit()) + "".join(w for w in words if w.isdigit())
            tail = " ".join(words[-2:]) if len(words) > 2 else ""      # expedition 33
            head = " ".join(words[:2]) if len(words) > 2 else ""       # red dead, clair obscur
            for form in (name.lower(), tail, head, short if len(short) >= 3 else ""):
                if form and re.search(rf"\b{re.escape(form)}\b", low):
                    return name
        if lib is not None and re.search(r"\bgta\b", low):
            g = lib.named("gta")
            return g.name if g else None
        return None

    def notes(self, user_text: str, last_reply: str = "") -> list[str]:
        out = []
        asking = self.get("asking")
        if asking and self.clock() - asking["t"] <= ASK_WITHIN_S and asking.get("game"):
            self.put("asking", None)
            if not NOT_AN_ANSWER.match(user_text) and len(user_text.split()) >= 2:
                self.set_progress(asking["game"], user_text)
                out.append(f"That's where they are in {asking['game']} now (keep it in mind): react to it, and never "
                           "mention anything in the story past that point")
        playing = self.playing
        game = playing or self.mentioned(user_text)
        if not game:
            return out
        p = self.progress(game)
        where = f" They last said they were at: \"{p['text']}\"." if p else " You don't know how far they are."
        if playing:
            out.append(f"They're playing {game} right now (game mode).{where} If they ask for help (a boss, a puzzle, where "
                       "to find something), look it up with web_search and give just the practical tip in one short sentence. "
                       "No spoilers: nothing about the story past where they are")
        elif not out:
            mins = sum(r["minutes"] for r in self.sessions(7, game))
            week = f" They played it for {hours_words(mins)} this week." if mins else ""
            out.append(f"They play {game} on this laptop.{week}{where} Never spoil anything past that and don't make up "
                       "story details; if you don't know something about the game, say so or look it up")
        return out

    def route(self, user_text: str, last_reply: str = "") -> tuple[str, dict] | None:
        if TIME_ASK.search(user_text):
            game = self.mentioned(user_text)
            days = 1 if TODAY.search(user_text) else 7
            return "game_time", {"game": game or "", "days": days}
        return None

    # ----- the tool -----
    def spoken_time(self, game: str = "", days: int = 7) -> str:
        if game:
            lib = self.library()
            g = lib.named(game) if lib is not None else None
            game = g.name if g else game
        span = "today" if days <= 1 else "this week" if days <= 7 else f"in the last {days} days"
        rows = self.sessions(days, game or None)
        if days <= 1:
            rows = [r for r in rows if r["started"][:10] == self.today()]
        if self.playing and (not game or self.playing == game):
            cur = self.get("playing")
            rows = [{"game": cur["game"], "started": "", "minutes": int((self.clock() - cur["t"]) // 60)}, *rows]
        if not rows:
            return f"You haven't played {game or 'anything'} {span}, as far as I've seen."
        if game:
            total = sum(r["minutes"] for r in rows)
            return f"{hours_words(total)} of {game} {span}, over {len(rows)} session{'s' if len(rows) != 1 else ''}."
        totals: dict[str, int] = {}
        for r in rows:
            totals[r["game"]] = totals.get(r["game"], 0) + r["minutes"]
        parts = [f"{hours_words(m)} of {g}" for g, m in sorted(totals.items(), key=lambda kv: -kv[1])]
        return f"{span.capitalize()}: " + (parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]) + "."
