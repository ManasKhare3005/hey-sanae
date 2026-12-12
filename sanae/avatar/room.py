"""Her room on her own screen: the furniture list (data/room.json) the page builds the room from.

Each item is {"type": <kind>, "x": metres from her (+ = toward the laptop side of the screen), optional
"y", "z" (behind her is negative), "color" "#rrggbb", "scale", "flip"}. Kinds the page knows: window, sofa,
plant, lamp, shelf, poster, rug, string_lights, clock, frame, beanbag, desk. Add a line to add a thing.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from ..config import resolve_path

log = logging.getLogger(__name__)

KINDS = {"window", "sofa", "plant", "lamp", "shelf", "poster", "rug", "string_lights", "clock", "frame",
         "beanbag", "desk"}

# x is "toward the laptop" (the page mirrors it when her screen is on the laptop's other side)
DEFAULT = {
    "wall": "#d9c7b0",
    "floor": "#8a6a4f",
    "items": [                                     # her screen shows about x -0.7 .. 1.4 of the back wall
        {"type": "window", "x": 0.75, "y": 1.35},
        {"type": "string_lights", "x": 0.75, "y": 1.92},
        {"type": "sofa", "x": 0.15, "color": "#6f7f99"},
        {"type": "plant", "x": 1.3, "z": -1.1, "scale": 0.85},
        {"type": "shelf", "x": -0.45, "y": 1.62},
        {"type": "lamp", "x": -0.55},
    ],
}


def load(path: str | Path = "data/room.json") -> dict:
    """The room, written with the default furniture the first time. Unknown kinds are left out."""
    p = resolve_path(path)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(DEFAULT, indent=1), encoding="utf-8")
    try:
        room = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("room: %s is not valid JSON (%s); using the default room", p, exc)
        room = DEFAULT
    items = [i for i in room.get("items", []) if isinstance(i, dict) and i.get("type") in KINDS]
    return {"wall": room.get("wall", DEFAULT["wall"]), "floor": room.get("floor", DEFAULT["floor"]), "items": items}


# ----- changing the room (her tools: "put a beanbag in your room") -----
WALL = {"poster", "frame", "clock", "shelf", "string_lights"}
NAMES = {"string lights": "string_lights", "fairy lights": "string_lights", "lights": "string_lights",
         "couch": "sofa", "picture": "frame", "painting": "frame", "photo": "frame", "bookshelf": "shelf",
         "books": "shelf", "bean bag": "beanbag", "table": "desk", "carpet": "rug", "plants": "plant"}
# free places on the part of the wall / floor her screen shows (x toward the laptop)
WALL_SPOTS = [(1.58, 1.45), (-0.62, 1.28), (0.18, 1.97), (1.58, 1.0)]
FLOOR_SPOTS = [1.3, -0.55, 1.62, -0.78, 0.95]
COLOURS = {"red": "#c25b56", "blue": "#5b7fa8", "navy": "#3d4e73", "green": "#6e9b78", "yellow": "#e0b252",
           "orange": "#d98c5f", "pink": "#e8a0a8", "purple": "#8e6aa1", "white": "#efe9e1", "black": "#34302e",
           "grey": "#8b8b8b", "gray": "#8b8b8b", "brown": "#8a6a4f", "beige": "#d9c7b0", "teal": "#4f9a96"}


def kind_of(name: str) -> str | None:
    words = [w for w in name.lower().replace("-", " ").split() if w not in COLOURS and w not in ("a", "an", "some", "the")]
    n = " ".join(words)
    n = NAMES.get(n, n)
    n = n[:-1] if n.endswith("s") and n[:-1] in KINDS else n
    n = n.replace(" ", "_")
    return n if n in KINDS else None


def _save(room: dict, path) -> None:
    resolve_path(path).write_text(json.dumps({k: room[k] for k in ("wall", "floor", "items")}, indent=1),
                                  encoding="utf-8")


def add(name: str, colour: str = "", path: str | Path = "data/room.json") -> str:
    kind = kind_of(name)
    if kind is None:
        return f"I don't know how to make a {name} yet. I can do: " + ", ".join(sorted(k.replace("_", " ") for k in KINDS)) + "."
    room = load(path)
    items = room["items"]
    item: dict = {"type": kind}
    if kind in WALL:
        taken = [(i["x"], i.get("y", 1.5)) for i in items if i["type"] in WALL or i["type"] == "window"]
        spot = next((s for s in WALL_SPOTS if all(abs(s[0] - x) > 0.4 or abs(s[1] - y) > 0.35 for x, y in taken)), None)
        if spot is None:
            return "My walls are full. Take something down first?"
        item["x"], item["y"] = spot
    else:
        taken = [i["x"] for i in items if i["type"] not in WALL and i["type"] not in ("window", "rug")]
        x = next((s for s in FLOOR_SPOTS if all(abs(s - t) > 0.35 for t in taken)), None)
        if x is None and kind != "rug":
            return "There's no floor space left. Want me to move something out?"
        item["x"] = x if x is not None else 0.3
    hexcode = COLOURS.get(colour.lower().strip()) if colour else None
    if hexcode:
        item["color"] = hexcode
    items.append(item)
    _save(room, path)
    return f"Added a {(colour + ' ') if hexcode else ''}{kind.replace('_', ' ')} to my room."


def remove(name: str, path: str | Path = "data/room.json") -> str:
    kind = kind_of(name)
    room = load(path)
    for i in range(len(room["items"]) - 1, -1, -1):
        if room["items"][i]["type"] == kind:
            room["items"].pop(i)
            _save(room, path)
            return f"Took the {kind.replace('_', ' ')} out of my room."
    return f"There's no {name} in my room."


def describe(path: str | Path = "data/room.json") -> str:
    kinds = [i["type"].replace("_", " ") for i in load(path)["items"]]
    return "In my room: " + ", ".join(kinds) + "." if kinds else "My room is empty right now."


def version(path: str | Path = "data/room.json") -> float:
    p = resolve_path(path)
    return p.stat().st_mtime if p.exists() else 0.0
