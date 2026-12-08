"""Gaming together (gaming.py): sessions from game mode, progress in their words, no spoilers."""
import random

from sanae.gamelib import Game, Library
from sanae.gaming import Gaming, hours_words
from tests.test_journal import Embed


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def store(tmp_path):
    from sanae.memory import MemoryStore

    return MemoryStore(":memory:", Embed())


def lib():
    games = [Game("Red Dead Redemption 2", "a", "steam"), Game("Clair Obscur: Expedition 33", "b", "steam"),
             Game("Grand Theft Auto V Enhanced", "c", "steam")]
    return Library(scanner=lambda: games, procs=lambda: [])


def test_a_session_then_how_far_did_you_get_then_the_answer_is_kept(tmp_path):
    clock = Clock()
    library = lib()
    g = Gaming(store(tmp_path), clock, library=lambda: library, rng=random.Random(1))
    assert g.start_line("Clair Obscur: Expedition 33") is None               # nothing known yet: the usual hello
    g.started("Clair Obscur: Expedition 33")
    assert g.playing == "Clair Obscur: Expedition 33"
    note = g.notes("how do I beat the mime")[0]
    assert "playing Clair Obscur: Expedition 33 right now" in note and "web_search" in note and "No spoilers" in note
    clock.t += 95 * 60
    g.ended("Clair Obscur: Expedition 33")
    assert g.playing is None and g.moments(clock()) == []                    # not right away
    clock.t += 5 * 60
    m = g.moments(clock())
    assert len(m) == 1 and "1 hour 35 minutes" in m[0].situation and "how far they got" in m[0].situation
    g.used(m[0], clock())
    assert g.moments(clock()) == []                                           # asked once
    clock.t += 60
    note = g.notes("just beat the first axon, starting act 2")
    assert "That's where they are in Clair Obscur" in note[0]
    assert g.progress("Clair Obscur: Expedition 33")["text"] == "just beat the first axon, starting act 2"
    line = g.start_line("Clair Obscur: Expedition 33")
    assert "just beat the first axon, starting act 2" in line
    # talking about it later: where they are + no spoilers + this week's time
    later = g.notes("should I level Maelle or Lune in expedition 33")
    assert "first axon" in later[0] and "Never spoil" in later[0] and "1 hour 35 minutes this week" in later[0]
    assert g.notes("what's the weather") == []


def test_a_no_or_a_short_session_isnt_progress(tmp_path):
    clock = Clock()
    g = Gaming(store(tmp_path), clock, library=lambda: lib())
    g.started("Red Dead Redemption 2")
    clock.t += 10 * 60
    g.ended("Red Dead Redemption 2")
    clock.t += 5 * 60
    assert g.moments(clock()) == []                                           # 10 min: not worth asking
    g.put("ended", {"game": "Red Dead Redemption 2", "t": clock(), "minutes": 60})
    clock.t += 3 * 60
    g.used(g.moments(clock())[0], clock())
    g.notes("nah not now")
    assert g.progress("Red Dead Redemption 2") is None


def test_play_time_route_and_answer(tmp_path):
    clock = Clock()
    library = lib()
    g = Gaming(store(tmp_path), clock, library=lambda: library)
    for game, mins in (("Red Dead Redemption 2", 120), ("Grand Theft Auto V Enhanced", 45), ("Red Dead Redemption 2", 30)):
        g.started(game)
        clock.t += mins * 60
        g.ended(game)
        clock.t += 3600
    assert g.route("how long did I play red dead this week?") == ("game_time", {"game": "Red Dead Redemption 2", "days": 7})
    assert g.route("how much did I game today") == ("game_time", {"game": "", "days": 1})
    assert g.route("let's play a game") is None
    assert g.spoken_time("red dead") == "2 hours 30 minutes of Red Dead Redemption 2 this week, over 2 sessions."
    assert g.spoken_time() == "This week: 2 hours 30 minutes of Red Dead Redemption 2 and 45 minutes of Grand Theft Auto V Enhanced."
    assert g.mentioned("gta online with friends later") == "Grand Theft Auto V Enhanced"
    assert g.mentioned("rdr2 is so pretty") == "Red Dead Redemption 2"
    assert hours_words(60) == "1 hour" and hours_words(1) == "1 minute"
