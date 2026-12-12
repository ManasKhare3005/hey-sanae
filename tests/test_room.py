"""Her room's furniture list (sanae/avatar/room.py)."""
import json

from sanae.avatar.room import DEFAULT, load


def test_first_load_writes_the_default_room(tmp_path):
    path = tmp_path / "room.json"
    room = load(path)
    assert path.exists() and room["items"] == DEFAULT["items"]


def test_unknown_things_are_left_out_and_bad_json_falls_back(tmp_path):
    path = tmp_path / "room.json"
    path.write_text(json.dumps({"items": [{"type": "sofa", "x": 0}, {"type": "dragon", "x": 1}]}), encoding="utf-8")
    assert [i["type"] for i in load(path)["items"]] == ["sofa"]
    path.write_text("{oops", encoding="utf-8")
    assert load(path)["items"] == DEFAULT["items"]


def test_adding_and_removing_things(tmp_path):
    from sanae.avatar.room import add, describe, remove

    path = tmp_path / "room.json"
    assert add("a pink poster", "pink", path) == "Added a pink poster to my room."
    assert add("bean bag", "", path) == "Added a beanbag to my room."
    assert "dragon" in add("dragon", "", path)
    assert "poster" in describe(path) and "beanbag" in describe(path)
    assert remove("posters", path) == "Took the poster out of my room."
    assert remove("poster", path) == "There's no poster in my room."
