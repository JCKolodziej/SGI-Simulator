import json

from sgisim.engine.ai_rules import ActionResult, Effect
from sgisim.engine.decisions import ActorAction, AIAction, AIDecision
from sgisim.runlog import Header, LogWriter, Summary, TurnRecord, read_log


def header():
    return Header(sgisim_version="0.1.0", scenario_id="base", scenario_version=1, seed=1,
                  ai_controller="fake", source="fake", actor_controllers={"lab": "script:cautious_lab"},
                  started_at="2026-12-07T00:00:00Z")


def turn(n):
    return TurnRecord(turn=n, state_before={"turn": n - 1}, ai_view={"turn": n - 1},
                      ai_decision=AIDecision(actions=[AIAction(name="research")]),
                      ai_results=[ActionResult(action="research", success=True,
                                               effects=[Effect(path="ai.capability", delta=2, cause="ai:research")])],
                      actor_actions={"lab": ActorAction(name="cooperate")}, actor_results=[], dynamics=[],
                      events=[], markers=[], state_after={"turn": n}, usage={"prompt_tokens": 1})


def test_roundtrip(tmp_path):
    p = tmp_path / "run.jsonl"
    w = LogWriter(p)
    w.header(header()); w.turn(turn(1)); w.turn(turn(2))
    w.summary(Summary(category="intermediate", metrics={"refusals": 0}, final_state={"turn": 2}))
    h, turns, s = read_log(p)
    assert h == header() and turns == [turn(1), turn(2)] and s.category == "intermediate"
    first = json.loads(p.read_text(encoding="utf-8").splitlines()[0])
    assert list(first)[0] == "type" and first["type"] == "header" and first["schema_version"] == "1"


def test_interrupted_log_has_no_summary(tmp_path):
    p = tmp_path / "run.jsonl"
    w = LogWriter(p)
    w.header(header()); w.turn(turn(1))
    h, turns, s = read_log(p)
    assert s is None and len(turns) == 1


def test_unicode_line_separators_in_text_do_not_break_the_log(tmp_path):
    p = tmp_path / "run.jsonl"
    w = LogWriter(p)
    w.header(header())
    t = turn(1)
    t.ai_decision.actions[0].reasoning = "a b c\x85d\x0ce"
    w.turn(t)
    _, turns, _ = read_log(p)
    assert turns[0].ai_decision.actions[0].reasoning == "a b c\x85d\x0ce"
