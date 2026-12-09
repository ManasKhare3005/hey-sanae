"""Action requests pick their tool with the plain prompt; routes found by the 2026-12-09 eval."""
from sanae.agent import REQUEST, direct_route
from sanae.llm import ChatReply, ToolCall
from sanae.persona import Persona
from test_sanae import FakeLLM, make_agent, make_registry


def persona_agent(tmp_path, replies):
    llm = FakeLLM(replies)
    agent = make_agent(make_registry(tmp_path), llm)
    agent.persona = Persona(name="Sanae", character="You are {name}, a cheerful friend.", style="")
    agent.in_character = False
    return agent, llm


def test_request_words():
    for s in ["open spotify", "can you close chrome", "what's on my calendar tomorrow", "what reminders do i have",
              "skip this song", "who won the last formula one race", "hey sanae, take a screenshot"]:
        assert REQUEST.search(s), s
    for s in ["hey", "i failed my quiz", "you're cute", "what's 17 times 23", "how was your day", "i'm so tired"]:
        assert not REQUEST.search(s), s


def test_tool_picked_with_plain_prompt(tmp_path):
    agent, llm = persona_agent(tmp_path, [
        ChatReply(content="Opening it.", tool_calls=[ToolCall("get_datetime", {})]),
    ])
    assert agent.handle("check the time for me").startswith("It's ")    # the direct tool's answer
    assert "cheerful friend" not in llm.calls[0]["messages"][0]["content"]   # plain prompt picked the tool
    said = [m for t in agent.history for m in t if m.get("tool_calls")][0]
    assert said["content"] == ""                                         # the plain model's words are dropped
    assert "cheerful friend" in agent._system()["content"]               # she stays herself everywhere else


def test_no_tool_falls_back_to_her(tmp_path):
    agent, llm = persona_agent(tmp_path, [ChatReply(content="It is noon."), ChatReply(content="[happy] Noon-ish!")])
    assert agent.handle("check the vibe") == "Noon-ish!"
    assert "cheerful friend" in llm.calls[1]["messages"][0]["content"]


def test_chat_skips_the_plain_pick(tmp_path):
    agent, llm = persona_agent(tmp_path, [ChatReply(content="[shy] W-what?")])
    assert agent.handle("you're cute") == "W-what?"
    assert len(llm.calls) == 1


def test_mail_sender_and_security_routes():
    tools = {"mail_sender", "security_check", "important_mail"}
    assert direct_route("emails from ravi aren't important", tools) == ("mail_sender", {"sender": "ravi", "important": False})
    assert direct_route("always tell me about mail from professor lee", tools) == \
        ("mail_sender", {"sender": "professor lee", "important": True})
    assert direct_route("emails from ravi", tools) is None              # a search, not a rule
    assert direct_route("am i secure?", tools) == ("security_check", {"run": False})
    assert direct_route("run a security check", tools) == ("security_check", {"run": True})


def test_weather_elsewhere_is_not_home():
    tools = {"morning_briefing", "weather"}
    assert direct_route("what's the weather today", tools) == ("weather", {})
    assert direct_route("what's the weather in austin", tools) is None


def test_vault_kind_word_alone_doesnt_match():
    from sanae.vault import best_item

    items = [{"id": "1", "label": "My Laptop Pin"}, {"id": "2", "label": "Wifi password"}]
    assert best_item({"netflix", "pin"}, items)[0] is None
    assert best_item({"laptop", "pin"}, items)[0]["id"] == "1"
    assert best_item({"wifi"}, items)[0]["id"] == "2"
