"""Wiping a whole list asks first; single deletes can be undone for 15 minutes."""
from types import SimpleNamespace

from sanae.agent import direct_route
from sanae.tools import memory as memory_tools
from sanae.tools import us as us_tools
from sanae.tools.registry import ToolRegistry
from sanae.undo import Undo
from test_groceries import make
from test_sanae import api_client


def test_undo_brings_back_todos_and_reminders():
    client, rt = api_client()
    rt.ctx.confirm = lambda prompt: True
    rt.ctx.bus = rt.bus
    reg = ToolRegistry(context=rt.ctx)
    memory_tools.register(reg)
    assert reg.run("undo_last", {}).startswith("There's nothing")
    reg.run("add_todo", {"items": "milk, eggs"})
    reg.run("clear_todos", {"which": "milk"})
    assert reg.run("undo_last", {}) == "Put it back: milk."
    assert sorted(t.text for t in rt.ctx.todos.open()) == ["eggs", "milk"]
    reg.run("clear_todos", {"which": "all"})
    assert rt.ctx.todos.open() == []
    assert reg.run("undo_last", {}).startswith("Put it back: your whole todo list (2 items)")
    assert len(rt.ctx.todos.open()) == 2
    reg.run("set_reminder", {"text": "call mom", "when": "tomorrow at 5 pm"})
    reg.run("cancel_reminder", {"which": "mom"})
    assert reg.run("undo_last", {}) == "Put it back: the reminder call mom."
    assert [r.text for r in rt.ctx.reminders.pending()] == ["call mom"]


def test_clearing_the_whole_grocery_list_asks_and_can_be_undone():
    g, _ = make()
    asked = []
    ctx = SimpleNamespace(groceries=g, confirm=lambda p: asked.append(p) or False)
    reg = ToolRegistry(context=ctx)
    us_tools.register(reg)
    run = lambda name, **a: reg.tools[name].func(**a)
    run("add_groceries", items="2 cans of tomatoes, milk")
    assert run("clear_groceries", which="all") == "Okay, I left the grocery list alone." and len(g.items()) == 2
    assert asked == ["Clear all 2 things off the grocery list?"]
    ctx.confirm = lambda p: True
    run("clear_groceries", which="all")
    assert g.items() == []
    memory = ToolRegistry(context=ctx)
    memory.tools["undo_last"] = None
    from sanae.undo import undo_of

    assert undo_of(ctx).pop() == "Put it back: 2 grocery items."
    assert sorted((r["item"], r["qty"]) for r in g.items()) == [("milk", ""), ("tomatoes", "2 cans")]
    run("remove_groceries", items="milk")
    assert undo_of(ctx).pop() == "Put it back: milk (grocery list)."


def test_undo_window_and_route():
    t = {"now": 0}
    u = Undo(clock=lambda: t["now"])
    got = []
    u.push("x", lambda: got.append("x"))
    t["now"] = 16 * 60
    assert u.pop().startswith("There's nothing") and got == []
    tools = {"undo_last": 1}
    for said in ("undo that", "oops, put it back", "undo", "bring it back please", "I didn't mean that"):
        assert direct_route(said, tools) == ("undo_last", {}), said
    assert direct_route("put it back in the fridge after dinner", tools) != ("undo_last", {})
