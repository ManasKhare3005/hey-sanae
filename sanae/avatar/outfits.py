"""What she puts on today (her own screen): every morning she picks an outfit from her wardrobe for the
weather, the season and the day of the week. If you pick one in the wardrobe yourself, that's what she
wears for the rest of that day; her own choice comes back the next morning. A day starts at 4 AM.

The choice is a weighted draw seeded by the date (so it doesn't change on every restart), avoiding what
she wore yesterday. Outfits not in her model are ignored; unknown names get neutral weights.
"""
from __future__ import annotations

import datetime as dt
import random

# temperature bands (Fahrenheit, today's high) each outfit suits, and its moods
OUTFITS = {
    "varsity":       {"temp": (50, 78), "tags": {"casual"}},
    "snow_hoodie":   {"temp": (-40, 56), "tags": {"cozy", "winter", "rain"}},
    "grey_dress":    {"temp": (50, 72), "tags": {"weekday", "autumn", "winter"}},
    "mint_blouse":   {"temp": (70, 100), "tags": {"spring", "summer", "weekday"}},
    "red_dress":     {"temp": (-40, 60), "tags": {"winter", "festive"}},
    "biker_jacket":  {"temp": (48, 68), "tags": {"weekend", "autumn", "spring"}},
    "cream_cargo":   {"temp": (40, 62), "tags": {"cozy", "autumn", "winter", "casual"}},
    "black_dress":   {"temp": (58, 82), "tags": {"weekend", "evening"}},
    "denim_tie":     {"temp": (70, 95), "tags": {"weekend", "summer", "spring", "sunny"}},
    "blouse_navy":   {"temp": (58, 78), "tags": {"weekday", "spring", "autumn"}},
    "autumn_trench": {"temp": (45, 66), "tags": {"autumn", "rain"}},
    "white_dress":   {"temp": (76, 110), "tags": {"summer", "weekend", "sunny"}},
    "hoodie_skirt":  {"temp": (45, 66), "tags": {"casual", "weekday", "cozy"}},
    "knit_shorts":   {"temp": (62, 85), "tags": {"casual", "spring", "autumn"}},
    # dress-up looks: picked now and then, more around Halloween
    "vampire":       {"temp": (-40, 70), "tags": {"costume", "halloween", "winter"}},
    "witch_dress":   {"temp": (45, 75), "tags": {"costume", "halloween", "autumn"}},
    "space_suit":    {"temp": (-40, 80), "tags": {"costume", "weekend"}},
    "fantasy_coat":  {"temp": (50, 78), "tags": {"costume", "weekend", "spring"}},
    "rose_dress":    {"temp": (68, 95), "tags": {"weekend", "evening", "summer"}},
    "tactical":      {"temp": (40, 68), "tags": {"costume", "winter", "autumn"}},
}
SEASON = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
          6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}
RAINY = set(range(51, 68)) | set(range(80, 83)) | {95, 96, 99}     # Open-Meteo weather codes
SNOWY = set(range(71, 78)) | {85, 86}


def today(now: dt.datetime | None = None) -> str:
    """The date her day belongs to (until 4 AM it's still yesterday)."""
    now = now or dt.datetime.now()
    return (now - dt.timedelta(hours=4)).date().isoformat()


def weights(available: list[str], weather: dict | None, now: dt.datetime) -> dict[str, float]:
    high = (weather or {}).get("high")
    if high is not None and (weather or {}).get("unit") == "celsius":
        high = high * 9 / 5 + 32
    code = (weather or {}).get("day_code") or (weather or {}).get("code")
    rain = (weather or {}).get("rain") or 0
    season = SEASON[now.month]
    weekend = now.weekday() >= 5
    wet = (code in RAINY or code in SNOWY or rain >= 50) if code is not None or rain else False
    out = {}
    for name in available:
        o = OUTFITS.get(name, {"temp": (-40, 120), "tags": set()})
        w = 1.0
        if high is not None:
            lo, hi = o["temp"]
            off = 0 if lo <= high <= hi else min(abs(high - lo), abs(high - hi))
            w *= 1.0 if off == 0 else (1 - off / 12 if off < 10 else 0.0)   # far off the weather: never
        tags = o["tags"]
        if season in tags:
            w *= 1.8
        if weekend and "weekend" in tags:
            w *= 1.6
        if not weekend and "weekday" in tags:
            w *= 1.3
        if wet and ("rain" in tags or "cozy" in tags):
            w *= 2.2
        if wet and ("sunny" in tags or "summer" in tags):
            w *= 0.3
        if "festive" in tags and now.month == 12 and now.day >= 10:
            w *= 2.5
        if "costume" in tags:
            w *= 3.0 if "halloween" in tags and now.month == 10 and now.day >= 20 else 0.35
        out[name] = w
    return out


def choose(available: list[str], weather: dict | None, now: dt.datetime | None = None, yesterday: str = "") -> str:
    """Her pick for today from the outfits in her model."""
    now = now or dt.datetime.now()
    names = [n for n in available if n]
    if not names:
        return ""
    w = weights(names, weather, now)
    if not any(w.values()):
        w = {n: 1.0 for n in names}                         # nothing suits the weather: anything goes
    if yesterday in w and len(w) > 1:
        w[yesterday] *= 0.15                              # not the same thing two days running
    rng = random.Random(today(now))
    total = sum(w.values())
    r = rng.random() * total
    for name, v in w.items():
        r -= v
        if r <= 0:
            return name
    return names[-1]


def daily(look: dict, available: list[str], weather: dict | None, now: dt.datetime | None = None) -> tuple[str, dict]:
    """(outfit to wear, updated look record). `look` is data/avatar-look.json: if you picked today, yours
    stays; if she already chose today, hers stays; else she chooses now."""
    day = today(now)
    if look.get("outfit_day") == day and look.get("outfit"):
        return str(look["outfit"]), look
    pick = choose(available, weather, now, yesterday=str(look.get("outfit") or ""))
    if not pick:
        return str(look.get("outfit") or ""), look
    return pick, {**look, "outfit": pick, "outfit_by": "her", "outfit_day": day}
