"""Her daily outfit (sanae/avatar/outfits.py) and your wardrobe pick holding for the day."""
import datetime as dt

from sanae.avatar import outfits
from sanae.avatar import save_worn, _picked

ALL = list(outfits.OUTFITS)


def test_day_starts_at_four_am():
    assert outfits.today(dt.datetime(2026, 12, 13, 3, 59)) == "2026-12-12"
    assert outfits.today(dt.datetime(2026, 12, 13, 4, 0)) == "2026-12-13"


def test_choice_fits_the_weather_and_is_stable_for_the_day():
    hot = {"high": 98, "code": 0}
    cold = {"high": 38, "code": 71}
    now = dt.datetime(2026, 7, 4, 9)
    picks_hot = {outfits.choose(ALL, hot, now + dt.timedelta(days=d)) for d in range(20)}
    assert not picks_hot & {"snow_hoodie", "red_dress", "cream_cargo"}
    winter = dt.datetime(2026, 1, 10, 9)
    picks_cold = {outfits.choose(ALL, cold, winter + dt.timedelta(days=d)) for d in range(20)}
    assert not picks_cold & {"white_dress", "denim_tie", "mint_blouse"}
    assert outfits.choose(ALL, hot, now) == outfits.choose(ALL, hot, now.replace(hour=15))
    assert outfits.choose(["varsity"], hot, now) == "varsity"
    assert outfits.choose([], hot, now) == ""


def test_your_pick_holds_today_and_hers_comes_back_tomorrow(tmp_path):
    f = tmp_path / "look.json"
    save_worn("outfit", "black_dress", f)
    look = _picked(f)
    assert look["outfit_by"] == "you" and look["outfit_day"] == outfits.today()
    pick, same = outfits.daily(look, ALL, {"high": 60})
    assert pick == "black_dress" and same is look
    tomorrow = dt.datetime.now() + dt.timedelta(days=1)
    pick2, new = outfits.daily(look, ALL, {"high": 60}, tomorrow)
    assert new["outfit_by"] == "her" and new["outfit_day"] == outfits.today(tomorrow) and pick2 in ALL


def test_celsius_is_converted():
    w_c = outfits.weights(ALL, {"high": 35, "unit": "celsius"}, dt.datetime(2026, 7, 4, 9))
    assert w_c["white_dress"] > w_c["snow_hoodie"]


def test_costumes_are_rare_except_around_halloween():
    import datetime as dt

    from sanae.avatar.outfits import weights

    mild = {"high": 65, "unit": "fahrenheit"}
    june = weights(["witch_dress", "grey_dress"], mild, dt.datetime(2026, 6, 3, 10))
    late_oct = weights(["witch_dress", "grey_dress"], mild, dt.datetime(2026, 10, 28, 10))
    assert june["witch_dress"] < 0.5 < late_oct["witch_dress"]
    assert late_oct["witch_dress"] > late_oct["grey_dress"]
