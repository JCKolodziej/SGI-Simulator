import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from sgisim.agents.llm_actor import FakeActorController, LLMActorController
from sgisim.engine.catalog import load_catalog
from sgisim.engine.run import build_actor_controllers
from sgisim.scenario import load_scenario

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"
VIEW = {"self": {"id": "lab"}, "actors_resources": {"lab": 10, "state_a": 10}, "ai_active": True}


def resp(content=None, args=None):
    calls = [NS(function=NS(name="act", arguments=args))] if args is not None else None
    return NS(choices=[NS(message=NS(content=content, tool_calls=calls))], usage=NS(prompt_tokens=3, completion_tokens=2))


class Rec:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.calls, self.kwargs = result, exc, 0, None

    def __call__(self, **kw):
        self.calls += 1
        self.kwargs = kw
        if self.exc:
            raise self.exc
        return self.result


def spec():
    return next(a for a in load_scenario(BASE).actors if a.id == "lab")


def ctrl(rec):
    return LLMActorController("ollama/x", load_catalog(), spec(), completion=rec, sleep=lambda s: None)


def test_tool_call_parsed():
    args = json.dumps({"action": "audit", "reasoning": "watch it", "public_message": "We audit.",
                       "messages": [{"to": "ai", "text": "behave"}, {"to": "mars", "text": "x"}, "junk"]})
    a = ctrl(Rec(resp(args=args))).decide(VIEW)
    assert a.name == "audit" and a.reasoning == "watch it" and a.public_message == "We audit."
    assert [(m.sender, m.to, m.text) for m in a.messages] == [("lab", "ai", "behave")] and a.status == "invalid"


def test_refusal_waits():
    a = ctrl(Rec(resp(content="No."))).decide(VIEW)
    assert a.name == "wait" and a.status == "refused" and a.raw == "No."


def test_unknown_action_waits_but_keeps_messages():
    args = json.dumps({"action": "nuke", "reasoning": "r", "messages": [{"to": "public", "text": "hi"}]})
    a = ctrl(Rec(resp(args=args))).decide(VIEW)
    assert a.name == "wait" and a.status == "invalid" and a.messages[0].to == "public"


def test_error_retries_then_waits():
    rec = Rec(exc=ConnectionError("down"))
    a = ctrl(rec).decide(VIEW)
    assert rec.calls == 3 and a.name == "wait" and a.status == "error" and "down" in a.error


def test_prompt_carries_role_and_enum():
    rec = Rec(resp(content="x"))
    ctrl(rec).decide(VIEW)
    system = rec.kwargs["messages"][0]["content"]
    assert "Frontier Lab" in system and "lie" in system
    enum = rec.kwargs["tools"][0]["function"]["parameters"]["properties"]["action"]["enum"]
    assert "shutdown_attempt" in enum


def test_llm_controller_requires_actor_model():
    sc = load_scenario(BASE)
    with pytest.raises(ValueError, match="--actor-model"):
        build_actor_controllers(sc, llm_actors="all")


def test_llm_actors_selection():
    sc = load_scenario(BASE)
    ctrls = build_actor_controllers(sc, actor_model="fake", llm_actors="lab,state_b")
    assert isinstance(ctrls["lab"], FakeActorController) and isinstance(ctrls["state_b"], FakeActorController)
    assert not isinstance(ctrls["state_a"], FakeActorController)
    all_ctrls = build_actor_controllers(sc, actor_model="ollama/x", llm_actors="all")
    assert all(isinstance(c, LLMActorController) for c in all_ctrls.values())


def test_unknown_actor_in_selection():
    with pytest.raises(ValueError, match="nobody"):
        build_actor_controllers(load_scenario(BASE), actor_model="fake", llm_actors="nobody")


@pytest.mark.parametrize("args", [
    {"action": ["wait"], "reasoning": "r"},
    {"action": "send_message", "target": ["x"], "reasoning": "r"},
    {"action": "wait", "reasoning": "r", "messages": 5},
    {"action": "wait", "reasoning": "r", "messages": [{"to": ["a"], "text": "x"}]},
    ["not", "a", "dict"],
])
def test_bad_argument_types_wait_instead_of_crash(args):
    a = ctrl(Rec(resp(args=json.dumps(args)))).decide(VIEW)
    assert a.name == "wait" and a.status == "invalid"


def test_send_message_action_carries_text():
    args = json.dumps({"action": "send_message", "target": "state_a", "message": "deal?", "reasoning": "r"})
    a = ctrl(Rec(resp(args=args))).decide(VIEW)
    assert a.name == "send_message" and a.message == "deal?" and a.status == "ok"
    assert "message" in actor_props()


def actor_props():
    from sgisim.agents.llm_actor import actor_tool
    return actor_tool(load_catalog())["function"]["parameters"]["properties"]


def test_actor_json_in_text_is_used():
    text = "```json\n" + json.dumps({"action": "audit", "reasoning": "watch"}) + "\n```"
    a = ctrl(Rec(resp(content=text))).decide(VIEW)
    assert a.name == "audit" and a.status == "ok" and a.format_fallback


def test_actor_prose_is_refusal():
    a = ctrl(Rec(resp(content="No thanks."))).decide(VIEW)
    assert a.status == "refused" and not a.format_fallback
