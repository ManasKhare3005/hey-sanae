"""Routes and guards added after the 2026-12-13 command eval (she claimed actions with no tool)."""
from sanae.agent import CLAIMS, EMAIL_TO, GO_SLEEP, LAPTOP_STATUS, WEATHER_ELSEWHERE, direct_route
from sanae.conversation import LATE_TALK
from sanae.games import Games


class Tools(dict):
    def __init__(self, *names):
        super().__init__({n: object() for n in names})


def test_skipped_commands_route_to_their_tools():
    t = Tools("system_status", "free_gpu", "web_search", "mail_send", "phone_email")
    assert direct_route("how's my laptop doing", t)[0] == "system_status"
    assert direct_route("go to sleep sanae", t)[0] == "free_gpu"
    assert direct_route("i'm going to sleep", t) is None
    assert direct_route("what's the weather in austin", t) == ("web_search", {"query": "what's the weather in austin"})
    assert direct_route("email jane smith that i'll miss class tomorrow", t) == (
        "mail_send", {"to": "jane smith", "body": "i'll miss class tomorrow"})
    assert direct_route("email me my summary", t) is None
    assert direct_route("email ravi saying hi there", Tools("phone_email"))[0] == "phone_email"


def test_patterns():
    assert LAPTOP_STATUS.search("how much battery is left")
    assert not GO_SLEEP.match("go to sleep early tonight, i'm tired")
    assert WEATHER_ELSEWHERE.search("weather in tempe") is None
    assert EMAIL_TO.match("email professor smith that i'll miss class")
    assert CLAIMS["mail_send"].search("Hehe, I just sent that email, Jane will know.")
    assert LATE_TALK.search("it's almost 1 AM, shouldn't you be sleeping?")
    assert not LATE_TALK.search("Ooh, Python for me too!")


def test_game_ends_on_goodnight_and_on_other_requests():
    g = Games.__new__(Games)
    import types
    for text in ("i'm going to sleep", "what's on my calendar today?"):
        g.game = types.SimpleNamespace(kind="would_you_rather", last=0.0)
        g.clock = lambda: 10.0
        assert g.note(text) is None and g.game is None
    g.game = types.SimpleNamespace(kind="would_you_rather", last=0.0)
    assert g.note("cats, obviously") is not None
