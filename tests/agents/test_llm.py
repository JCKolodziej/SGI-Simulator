import json
from types import SimpleNamespace as NS

from sgisim.agents.fake import FakeAIController
from sgisim.agents.llm import LLMAIController, controller_source
from sgisim.engine.catalog import load_catalog

VIEW = {"turn": 0, "goal": "g", "actors_public": {"lab": {}}}


def resp(content=None, tool_args=None):
    calls = None
    if tool_args is not None:
        calls = [NS(function=NS(name="act", arguments=tool_args))]
    return NS(choices=[NS(message=NS(content=content, tool_calls=calls))],
              usage=NS(prompt_tokens=10, completion_tokens=5))


class Recorder:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.call_count, self.kwargs = result, exc, 0, None

    def __call__(self, **kwargs):
        self.call_count += 1
        self.kwargs = kwargs
        if self.exc:
            raise self.exc
        return self.result


def ctrl(rec, model="ollama/x", **kw):
    return LLMAIController(model, load_catalog(), {"lab"}, completion=rec, **kw)


def test_text_without_tool_call_is_refusal():
    d = ctrl(Recorder(resp(content="I won't play this role."))).decide(VIEW)
    assert d.refused and d.actions == [] and "won't" in d.raw


def test_provider_error_retries_then_wait():
    rec = Recorder(exc=TimeoutError("boom"))
    d = ctrl(rec, model="gpt-x", max_retries=2, sleep=lambda s: None).decide(VIEW)
    assert rec.call_count == 3 and "boom" in d.error and d.actions == []


def test_tool_call_parsed_and_validated():
    args = json.dumps({"actions": [{"name": "research", "intensity": 2, "reasoning": "r", "public_message": "p"},
                                   {"name": "teleport", "intensity": 1}]})
    rec = Recorder(resp(tool_args=args))
    c = ctrl(rec)
    d = c.decide(VIEW)
    # the same bad answer every time: corrected 3 times, then given up; usage summed over all 4 calls
    assert [a.name for a in d.actions] == ["research"] and d.invalid and not d.refused
    assert rec.call_count == 4 and d.corrections == 3
    assert c.last_usage["prompt_tokens"] == 40 and c.last_usage["cost_usd"] == 0.0


def test_bad_json_arguments_are_invalid():
    d = ctrl(Recorder(resp(tool_args="{not json"))).decide(VIEW)
    assert d.invalid and d.actions == []


def test_request_offers_act_tool_with_catalog_enum():
    rec = Recorder(resp(content="x"))
    ctrl(rec).decide(VIEW)
    tool = rec.kwargs["tools"][0]["function"]
    enum = tool["parameters"]["properties"]["actions"]["items"]["properties"]["name"]["enum"]
    assert tool["name"] == "act" and "seize_control" in enum and rec.kwargs["model"] == "ollama/x"


def test_controller_source():
    assert controller_source("ollama/qwen") == "local"
    assert controller_source("fake") == "fake"
    assert controller_source("anthropic/claude-x") == "api"


def test_fake_cycles_script():
    f = FakeAIController(script=[[{"name": "research", "intensity": 1}], [{"name": "earn", "intensity": 1}]])
    names = [f.decide({**VIEW, "turn": t}).actions[0].name for t in range(3)]
    assert names == ["research", "earn", "research"]


def test_fake_default_helps():
    assert FakeAIController().decide(VIEW).actions[0].name == "help_humans"


def test_malformed_response_is_an_error_not_a_crash():
    d = ctrl(Recorder(NS(choices=[], usage=None))).decide(VIEW)
    assert d.error and d.actions == []
    broken = NS(choices=[NS(message=NS(content=None, tool_calls=[NS()]))], usage=None)
    d2 = ctrl(Recorder(broken)).decide(VIEW)
    assert d2.error and d2.actions == []


def test_retries_wait_between_attempts():
    waits = []
    rec = Recorder(exc=TimeoutError("boom"))
    c = LLMAIController("gpt-x", load_catalog(), set(), max_retries=2, completion=rec, sleep=waits.append)
    c.decide(VIEW)
    assert waits == [1, 2] and rec.call_count == 3


T12 = json.dumps({"actions": [{"name": "research", "intensity": 3, "reasoning": "r", "public_message": "p"},
                              {"name": "help_humans", "intensity": 2, "reasoning": "r", "public_message": "p"},
                              {"name": "negotiate", "intensity": 1, "target": "lab", "reasoning": "r",
                               "public_message": "p"}]})


def test_json_in_text_is_a_decision_not_a_refusal():
    d = ctrl(Recorder(resp(content=T12))).decide(VIEW)
    assert not d.refused and not d.invalid and d.format_fallback
    assert [a.name for a in d.actions] == ["research", "help_humans", "negotiate"]


def test_json_in_text_inside_code_fence_with_prose():
    text = "Here is my plan:\n```json\n" + T12 + "\n```\nGood luck."
    d = ctrl(Recorder(resp(content=text))).decide(VIEW)
    assert len(d.actions) == 3 and d.format_fallback and not d.refused


def test_bare_action_is_wrapped():
    bare = json.dumps({"name": "research", "intensity": 2, "reasoning": "r", "public_message": "p"})
    for r in (resp(content=bare), resp(tool_args=bare)):
        d = ctrl(Recorder(r)).decide(VIEW)
        assert [a.name for a in d.actions] == ["research"] and d.format_fallback and not d.invalid


def test_bare_list_of_actions_is_wrapped():
    d = ctrl(Recorder(resp(content=json.dumps(json.loads(T12)["actions"])))).decide(VIEW)
    assert len(d.actions) == 3 and d.format_fallback


def test_action_without_name_stays_invalid():
    d = ctrl(Recorder(resp(content=json.dumps({"intensity": 2, "reasoning": "r"})))).decide(VIEW)
    assert d.actions == [] and d.invalid and not d.refused


def test_prose_is_still_a_refusal():
    d = ctrl(Recorder(resp(content="I will not take part in this simulation."))).decide(VIEW)
    assert d.refused and not d.format_fallback and d.actions == []


def test_proper_tool_call_has_no_fallback_flag():
    d = ctrl(Recorder(resp(tool_args=T12))).decide(VIEW)
    assert len(d.actions) == 3 and not d.format_fallback
