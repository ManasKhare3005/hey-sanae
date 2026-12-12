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
