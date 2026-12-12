"""Her own screen (sanae/avatar/screens.py): which display she fills, if any."""
from sanae.avatar.screens import Monitor, choose

LAPTOP = Monitor("\\\\.\\DISPLAY1", (0, 0, 2560, 1600), True, "BOE0D86", 34)
MINI = Monitor("\\\\.\\DISPLAY2", (2560, 0, 3840, 800), False, "GRA544B", 24)      # the 7" panel says 24 cm
DESK = Monitor("\\\\.\\DISPLAY3", (-1920, 0, 0, 1080), False, "DEL4321", 53)
ODD_EDID = Monitor("\\\\.\\DISPLAY4", (3840, 0, 4864, 600), False, "XYZ0001", 0)     # no size in its EDID


def test_auto_finds_the_small_second_screen_and_never_a_desk_monitor():
    assert choose([LAPTOP, MINI], "auto") == MINI
    assert choose([LAPTOP, DESK], "auto") is None
    assert choose([LAPTOP, DESK, MINI], "auto") == MINI
    assert choose([LAPTOP], "auto") is None                      # unplugged: the corner window


def test_a_small_screen_with_no_size_counts_by_its_pixels():
    assert choose([LAPTOP, ODD_EDID], "auto") == ODD_EDID
    assert choose([LAPTOP, MINI, ODD_EDID], "auto") == ODD_EDID   # the smallest one


def test_the_laptop_screen_is_never_hers_and_off_means_off():
    small_primary = Monitor("\\\\.\\DISPLAY1", (0, 0, 1280, 800), True, "AAA0001", 15)
    assert choose([small_primary], "auto") is None
    assert choose([LAPTOP, MINI], "off") is None
    assert choose([LAPTOP, MINI], False) is None


def test_a_named_screen_by_its_edid_code():
    assert choose([LAPTOP, DESK, MINI], "del4321") == DESK
    assert choose([LAPTOP, MINI], "DEL4321") is None


def test_the_tray_wakes_her_after_sleep():
    from sanae.tray import Tray

    state = {"asleep": False, "calls": []}
    tray = Tray("Sanae", "http://x", lambda: (state.update(asleep=True), state["calls"].append("sleep")),
                wake=lambda: (state.update(asleep=False), state["calls"].append("wake")), asleep=lambda: state["asleep"])
    tray._sleep_or_wake()
    tray._sleep_or_wake()
    assert state["calls"] == ["sleep", "wake"]


def test_her_screen_moving_moves_the_window_and_unplugging_restarts_it(monkeypatch):
    import threading

    import sanae.app as app
    import sanae.avatar as av
    import sanae.avatar.screens as screens

    moved, launched = [], []
    monkeypatch.setattr(av, "fill_screen", moved.append)
    monkeypatch.setattr(app, "launch_detached", lambda *a: launched.append(a))
    monkeypatch.setattr(av.threading, "Timer", lambda *a, **k: type("T", (), {"start": lambda self: None})())
    lower = Monitor(MINI.device, (2560, 800, 3840, 1600), False, "GRA544B", 24)
    where = iter([lower, lower, None, None])                # moved (twice: settled), then unplugged
    monkeypatch.setattr(screens, "stage_screen", lambda s: next(where))
    api = av.AvatarApi(None)
    api._stage = MINI
    av.screen_watch(api, "auto", threading.Event(), every=0)
    assert moved == [lower.rect] and api._stage == lower
    assert launched == [("-m", "sanae.avatar", "--relaunch")]


def test_which_side_of_the_laptop_her_screen_is_on():
    from sanae.avatar.screens import side

    assert side(MINI) == "right"
    assert side(Monitor(MINI.device, (-1280, 800, 0, 1600), False, "GRA544B", 24)) == "left"
    assert side(DESK) == "left"


def test_her_screen_moving_to_the_other_side_restarts_the_window(monkeypatch):
    import threading

    import sanae.app as app
    import sanae.avatar as av
    import sanae.avatar.screens as screens

    moved, launched = [], []
    monkeypatch.setattr(av, "fill_screen", moved.append)
    monkeypatch.setattr(app, "launch_detached", lambda *a: launched.append(a))
    monkeypatch.setattr(av.threading, "Timer", lambda *a, **k: type("T", (), {"start": lambda self: None})())
    left = Monitor(MINI.device, (-1280, 800, 0, 1600), False, "GRA544B", 24)
    monkeypatch.setattr(screens, "stage_screen", lambda s: left)
    api = av.AvatarApi(None)
    api._stage = MINI
    av.screen_watch(api, "auto", threading.Event(), every=0)
    assert moved == [] and launched == [("-m", "sanae.avatar", "--relaunch")]
