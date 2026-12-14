"""Now and then, a line about the weather (her room shows it too: dashboard/src/avatar/weather.ts).

Only for weather worth a word: rain, a storm, snow, a hot day, a cold morning, a windy one. Rare on
purpose: at most one line every 3 days, only while you're at the laptop, in the daytime, and even then
only by chance (so it lands at a random moment, not the minute the rain starts). Each kind of weather
at most once a day.
"""
from __future__ import annotations

import random
import time

from .initiative import Moment
from .part import Part

USING_S = 120
GAP_S = 3 * 24 * 3600
CHANCE = 0.02                   # per initiative tick (30 s) while it's worth a word: ~25 min on average
RAIN = set(range(51, 68)) | set(range(80, 83))
SNOW = set(range(71, 78)) | {85, 86}
STORM = {95, 96, 99}

SITUATIONS = {
    "storm": "There's a thunderstorm outside right now. You're watching it from your window, a little thrilled. "
             "Say one short line about it to {user} (cozy, maybe tell them to stay in). Don't invent details.",
    "rain": "It's raining outside right now and you love watching the rain from your window. Say one short, happy "
            "line about it to {user}. Don't invent details.",
    "snow": "It's snowing outside right now! Say one short, excited line about it to {user}. Don't invent details.",
    "hot": "It's really hot today ({temp}). You're fanning yourself in your room. Say one short line about the "
           "heat to {user} (maybe: drink some water). Don't invent details.",
    "cold": "It's a cold morning ({temp}) and you're hugging your arms to keep warm. Say one short line about the "
            "cold to {user} (cozy, maybe: wear something warm). Don't invent details.",
    "windy": "It's very windy outside today ({wind}). Say one short line about the wind to {user}. Don't invent details.",
}


def kind_of(w: dict | None, hour: int) -> str | None:
    """The weather worth a word right now, or None."""
    if not w:
        return None
    code = w.get("code")
    celsius = w.get("unit") == "celsius"
    t = w.get("now")
    f = None if t is None else (t * 9 / 5 + 32 if celsius else t)
    wind = w.get("wind")
    mph = None if wind is None else (wind / 1.609 if celsius else wind)
    if code in STORM:
        return "storm"
    if code in SNOW:
        return "snow"
    if code in RAIN:
        return "rain"
    if f is not None and f >= 95:
        return "hot"
    if f is not None and f < 40 and 6 <= hour < 11:
        return "cold"
    if mph is not None and mph >= 25:
        return "windy"
    return None


class WeatherTalk(Part):
    name = "weather"

    def __init__(self, store=None, clock=time.time, weather=None, idle=lambda: 0.0, rng=None):
        super().__init__(store, clock)
        self.weather = weather           # briefing.Weather (cached 30 min)
        self.idle = idle
        self.rng = rng or random.Random()

    def moments(self, now: float) -> list[Moment]:
        if self.weather is None or self.idle() > USING_S:
            return []
        d = self.now()
        if not 9 <= d.hour < 21 or now - (self.get("last") or 0) < GAP_S:
            return []
        try:
            w = self.weather.today()
        except Exception:
            return []
        if w is not None:
            w = {**w, "unit": getattr(self.weather, "units", "fahrenheit")}
        kind = kind_of(w, d.hour)
        key = f"{kind}:{d.date().isoformat()}"
        if kind is None or self.done(key) or self.rng.random() >= CHANCE:
            return []
        unit = "°C" if w.get("unit") == "celsius" else "°F"
        temp = f"{round(w['now'])}{unit}" if w.get("now") is not None else "today"
        wind = f"{round(w['wind'])} {'km/h' if unit == '°C' else 'mph'}" if w.get("wind") is not None else "gusty"
        return [Moment("weather", SITUATIONS[kind].replace("{temp}", temp).replace("{wind}", wind), key=key)]

    def used(self, moment, now: float):
        super().used(moment, now)
        self.put("last", now)
