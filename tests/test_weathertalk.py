import datetime as dt
import random

from sanae.weathertalk import WeatherTalk, kind_of


class FakeWeather:
    units = "fahrenheit"

    def __init__(self, w):
        self.w = w

    def today(self):
        return self.w


class Always(random.Random):
    def random(self):
        return 0.0


def at(h, day=14):
    return dt.datetime(2026, 12, day, h, 0).timestamp()


def test_kind_of_weather():
    assert kind_of({"code": 63, "now": 50}, 12) == "rain"
    assert kind_of({"code": 95, "now": 70}, 12) == "storm"
    assert kind_of({"code": 73, "now": 30}, 12) == "snow"
    assert kind_of({"code": 0, "now": 101}, 15) == "hot"
    assert kind_of({"code": 0, "now": 36}, 8) == "cold"
    assert kind_of({"code": 0, "now": 36}, 15) is None          # cold, but not a morning
    assert kind_of({"code": 0, "now": 70, "wind": 30}, 12) == "windy"
    assert kind_of({"code": 0, "now": 37, "unit": "celsius"}, 12) == "hot"
    assert kind_of({"code": 2, "now": 72, "wind": 5}, 12) is None
    assert kind_of(None, 12) is None


def test_rare_daytime_line_only_while_at_the_laptop():
    t = [at(12)]
    w = WeatherTalk(None, clock=lambda: t[0], weather=FakeWeather({"code": 63, "now": 55}), rng=Always())
    m = w.moments(t[0])
    assert len(m) == 1 and m[0].kind == "weather" and "rain" in m[0].situation
    w.used(m[0], t[0])
    t[0] = at(15)
    assert w.moments(t[0]) == []                                # once every 3 days at most
    t[0] = at(12, day=18)
    assert len(w.moments(t[0])) == 1
    t[0] = at(23, day=22)
    assert w.moments(t[0]) == []                                # not at night
    away = WeatherTalk(None, clock=lambda: at(12), weather=FakeWeather({"code": 63}), idle=lambda: 600, rng=Always())
    assert away.moments(at(12)) == []


def test_chance_keeps_it_rare():
    w = WeatherTalk(None, clock=lambda: at(12), weather=FakeWeather({"code": 63, "now": 55}), rng=random.Random(1))
    hits = sum(bool(w.moments(at(12))) for _ in range(500))
    assert 2 <= hits <= 25


def test_no_weather_no_line():
    w = WeatherTalk(None, clock=lambda: at(12), weather=FakeWeather({"code": 1, "now": 70}), rng=Always())
    assert w.moments(at(12)) == []
    assert WeatherTalk(None, clock=lambda: at(12), weather=None, rng=Always()).moments(at(12)) == []
