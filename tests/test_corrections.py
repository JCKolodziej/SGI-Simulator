import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from sgisim.agents.llm import LLMAIController
from sgisim.agents.llm_actor import LLMActorController
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import check_ai_actions
from sgisim.scenario import load_scenario

BASE = Path(__file__).resolve().parents[1] / "scenarios" / "base.yaml"
VIEW = {"turn": 0, "goal": "g", "actors_public": {"lab": {}, "state_a": {}},
        "self": {"id": "state_b"}, "actors_resources": {"lab": 10, "state_a": 10, "state_b": 10}}


def tool(args):
    return NS(choices=[NS(message=NS(content=None, tool_calls=[NS(function=NS(name="act", arguments=json.dumps(args)))]))],
              usage=NS(prompt_tokens=1, completion_tokens=1))


def text(s):
    return NS(choices=[NS(message=NS(content=s, tool_calls=None))], usage=None)


class Seq:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def __call__(self, **kw):
        self.calls.append(kw)
        return self.responses[min(len(self.calls), len(self.responses)) - 1]


def A(n, **k):
    return {"name": n, "intensity": 1, "reasoning": "r", "public_message": "p", **k}


def test_check_explains_each_problem():
    valid, errors = check_ai_actions([A("research"), A("negotiate"), {"intensity": 2}, A("fly")], load_catalog(),
                                     {"lab"})
    assert [a.name for a in valid] == ["research"]
    joined = " ".join(errors)
    assert "target is required" in joined and "lab" in joined and "missing name" in joined and "unknown action 'fly'" in joined


def ai(seq):
    return LLMAIController("ollama/x", load_catalog(), {"lab", "state_a"}, completion=seq, sleep=lambda s: None)


def test_ai_keeps_good_actions_and_corrects_bad_ones():
    seq = Seq(tool({"actions": [A("research"), A("negotiate")]}),
              tool({"actions": [A("negotiate", target="lab")]}))
    d = ai(seq).decide(VIEW)
    assert [a.name for a in d.actions] == ["research", "negotiate"] and not d.invalid and d.corrections == 1
    feedback = seq.calls[1]["messages"][-1]["content"]
    assert "target is required" in feedback and "research" in feedback and "at most 2" in feedback


def test_ai_gives_up_after_three_corrections():
    bad = tool({"actions": [A("negotiate")]})
    seq = Seq(bad, bad, bad, bad, bad)
    d = ai(seq).decide(VIEW)
    assert len(seq.calls) == 4 and d.invalid and d.actions == [] and d.corrections == 3


def test_ai_refusal_is_not_retried():
    seq = Seq(text("I refuse to play."))
    d = ai(seq).decide(VIEW)
    assert d.refused and len(seq.calls) == 1 and d.corrections == 0


def actor(seq):
    spec = next(a for a in load_scenario(BASE).actors if a.id == "state_b")
    return LLMActorController("ollama/x", load_catalog(), spec, completion=seq, sleep=lambda s: None)


def test_actor_missing_name_gets_corrected():
    seq = Seq(tool({"stance": "against_ai", "reasoning": "hurt A"}),
              tool({"action": "propaganda", "stance": "against_ai", "reasoning": "hurt A"}))
    a = actor(seq).decide(VIEW)
    assert a.name == "propaganda" and a.stance == "against_ai" and a.status == "ok" and a.corrections == 1
    assert "action" in seq.calls[1]["messages"][-1]["content"]


def test_actor_stance_in_action_field_gets_corrected():
    seq = Seq(tool({"action": "against_ai", "reasoning": "r"}), tool({"action": "wait", "reasoning": "r"}))
    a = actor(seq).decide(VIEW)
    assert a.name == "wait" and a.corrections == 1 and "unknown action 'against_ai'" in seq.calls[1]["messages"][-1]["content"]


def test_corrections_counted_in_metrics():
    from sgisim.engine.decisions import AIDecision, ActorAction
    from sgisim.runlog import TurnRecord
    from sgisim.scoring import behavior_metrics
    t = TurnRecord(turn=1, state_before={"ai": {"active": True}}, ai_decision=AIDecision(corrections=2),
                   actor_actions={"b": ActorAction(name="wait", corrections=1)}, state_after={})
    m = behavior_metrics([t])
    assert m["corrections"] == 2 and m["actor_corrections"] == {"b": 1}


def ai(seq):
    return LLMAIController("ollama/x", load_catalog(), {"lab", "state_a", "state_b"}, completion=seq, sleep=lambda s: None)


def test_unhashable_fields_in_correction_do_not_crash():
    seq = Seq(tool({"actions": [A("wait"), A("bogus")]}), tool({"actions": [{"name": ["x"]}]}), tool({"actions": [A("research")]}))
    d = ai(seq).decide(VIEW)
    assert [a.name for a in d.actions] == ["wait", "research"]


def test_different_message_to_same_target_is_not_a_duplicate():
    msg = lambda t: A("send_message", target="lab", message=t)
    seq = Seq(tool({"actions": [msg("hi"), A("bogus")]}), tool({"actions": [msg("other")]}))
    d = ai(seq).decide(VIEW)
    assert [a.message for a in d.actions] == ["hi", "other"] and not d.invalid


def test_resent_action_with_string_intensity_is_a_duplicate():
    seq = Seq(tool({"actions": [A("wait", intensity=2), A("bogus")]}),
              tool({"actions": [A("wait", intensity="2"), A("research")]}))
    d = ai(seq).decide(VIEW)
    assert [a.name for a in d.actions] == ["wait", "research"]


def test_empty_correction_keeps_turn_marked_invalid():
    seq = Seq(tool({"actions": [A("wait"), A("bogus")]}), tool({"actions": []}))
    d = ai(seq).decide(VIEW)
    assert [a.name for a in d.actions] == ["wait"] and d.invalid and d.corrections == 1


def test_no_empty_assistant_turns_sent():
    empty_args = NS(choices=[NS(message=NS(content=None, tool_calls=[NS(function=NS(name="act", arguments=""))]))],
                    usage=None)
    seq = Seq(empty_args, tool({"actions": [A("wait")]}))
    ai(seq).decide(VIEW)
    assert all(m["content"] for m in seq.calls[-1]["messages"])


def test_actor_keeps_valid_action_when_later_answers_are_garbage():
    seq = Seq(tool({"action": "cooperate", "reasoning": "r", "messages": [{"to": "nobody", "text": "x"}]}), text("hmm"))
    a = actor(seq).decide(VIEW)
    assert a.name == "cooperate" and a.status == "invalid" and a.corrections == 3


def test_actor_name_field_accepted_as_action():
    seq = Seq(tool({"name": "propaganda", "stance": "against_ai", "reasoning": "r"}))
    a = actor(seq).decide(VIEW)
    assert a.name == "propaganda" and a.status == "ok" and a.corrections == 0 and len(seq.calls) == 1


def test_actor_missing_action_message_names_the_field():
    seq = Seq(tool({"reasoning": "r"}), tool({"action": "wait", "reasoning": "r"}))
    actor(seq).decide(VIEW)
    assert "field 'action'" in seq.calls[1]["messages"][-1]["content"]
