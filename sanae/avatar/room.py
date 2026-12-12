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
