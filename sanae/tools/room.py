"""Her room on her own screen: add, remove and list furniture (sanae/avatar/room.py)."""
from __future__ import annotations

from ..avatar import room
from .registry import ToolRegistry


def register(reg: ToolRegistry):
    @reg.tool(
        "Put something in YOUR (Sanae's) room on your little screen: 'put a sofa in your room', 'add a red "
        "beanbag', 'get yourself a plant'. Things: sofa, plant, lamp, shelf, poster, rug, string lights, clock, "
        "picture frame, beanbag, desk.",
        params={"thing": {"type": "string", "description": "What to add, e.g. 'beanbag'"},
                "colour": {"type": "string", "description": "A colour if they said one, else empty"}},
        required=["thing"],
        direct=True,
    )
    def add_to_room(thing: str, colour: str = ""):
        return room.add(thing, colour or "")

    @reg.tool(
        "Take something out of YOUR (Sanae's) room: 'remove the plant from your room', 'get rid of the poster'.",
        params={"thing": {"type": "string", "description": "What to take out"}},
        required=["thing"],
        direct=True,
    )
    def remove_from_room(thing: str):
        return room.remove(thing)

    @reg.tool(
        "What's in YOUR (Sanae's) room: 'what's in your room?', 'what furniture do you have?'.",
        params={},
        required=[],
        direct=True,
    )
    def room_contents():
        return room.describe()
