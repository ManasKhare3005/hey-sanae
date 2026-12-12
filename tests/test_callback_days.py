"""Follow-ups say the day it really was ("how was your appointment today?" came a day late)."""
import datetime as dt

from sanae.initiative import TODAY, day_word

D = dt.datetime


def test_day_word():
    appt = D(2026, 12, 11, 11, 0)
    assert day_word(appt, D(2026, 12, 11, 15, 0)) == "today"
    assert day_word(appt, D(2026, 12, 12, 1, 30)) == "today"          # before 4 AM: still that day
    assert day_word(appt, D(2026, 12, 12, 12, 37)) == "yesterday"
    assert day_word(appt, D(2026, 12, 14, 9, 0)) == "on Friday"
    assert day_word(appt, D(2026, 12, 20, 9, 0)) == "on Dec 11"


def test_a_wrong_today_is_corrected():
    line = "You had that appointment with Kristie today, right? How'd it go?"
    assert TODAY.sub("yesterday", line) == "You had that appointment with Kristie yesterday, right? How'd it go?"
    assert TODAY.sub("yesterday", "How did it go earlier today?") == "How did it go yesterday?"
    assert TODAY.sub("yesterday", "Todays plan") == "Todays plan"


def test_callbacks_name_the_real_day_or_none_when_it_was_a_guess():
    from types import SimpleNamespace

    from sanae.friend import Thread
    from sanae.initiative import Initiative

    def moments(ask_after, now):
        friend = SimpleNamespace(due_threads=lambda n: [Thread(5, "Appointment with Kristie", ask_after, "open")])
        return Initiative._callbacks(SimpleNamespace(friend=friend), now)

    m = moments("2026-12-11T11:00", D(2026, 12, 12, 12, 37))[0]
    assert m.day == "yesterday" and "It was yesterday (it's Saturday now)" in m.situation
    m = moments("2026-12-10T18:00", D(2026, 12, 10, 20, 29))[0]          # no time said: day unknown
    assert m.day == "-" and "don't name a day" in m.situation
