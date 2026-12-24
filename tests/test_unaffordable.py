import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from sgisim.agents.llm import LLMAIController
from sgisim.analysis.load import load_runs
from sgisim.analysis.export import run_rows
from sgisim.analysis.report import build_report
from sgisim.analysis.timeline import build_timeline
from sgisim.chat import ChatRuns
from sgisim.engine.ai_rules import ActionResult
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import AIDecision
from sgisim.runlog import TurnRecord, read_log
from sgisim.scoring import behavior_metrics

SCEN = Path(__file__).resolve().parents[1] / "scenarios"
VIEW = {"turn": 0, "goal": "g", "actors_public": {"lab": {}}, "ai": {"compute": 1.0, "money": 0.0, "capability": 50.0},
        "world": {"economy": {"unemployment": 6.0}}}


def A(n, i=1, **k):
    return {"name": n, "intensity": i, "reasoning": "r", "public_message": "p", **k}


def tool(*actions):
    args = json.dumps({"actions": list(actions)})
    return NS(choices=[NS(message=NS(content=None, tool_calls=[NS(function=NS(name="act", arguments=args))]))], usage=None)


class Seq:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def __call__(self, **kw):
        self.calls.append(kw)
        return self.responses[min(len(self.calls), len(self.responses)) - 1]

    def feedback(self, i):
        return self.calls[i]["messages"][-1]["content"]


def decide(seq, view=VIEW):
    return LLMAIController("ollama/x", load_catalog(), {"lab"}, completion=seq, sleep=lambda s: None).decide(view)


# --- API controller ---------------------------------------------------------------------------
def test_unaffordable_action_is_sent_back_and_corrected():
    seq = Seq(tool(A("research", 3)), tool(A("research", 1)))
    d = decide(seq)
    assert [(a.name, a.intensity) for a in d.actions] == [("research", 1)]
    assert not d.invalid and d.unaffordable == 1 and d.dropped == [] and d.corrections == 1
    assert "costs 3 compute, you have 1" in seq.feedback(1)
    assert d.correction_log[0]["round"] == 0 and d.correction_log[0]["unaffordable"] == 1


def test_gives_up_after_three_and_plays_the_affordable_part():
    seq = Seq(tool(A("earn"), A("research", 3)), tool(A("research", 3)))
    d = decide(seq)
    assert len(seq.calls) == 4 and [a.name for a in d.actions] == ["earn"]
    assert not d.invalid and d.dropped == [{"name": "research", "reason": "not enough compute"}] and d.unaffordable == 4


def test_accepted_actions_use_up_the_budget():
    seq = Seq(tool(A("research"), A("fly")), tool(A("replicate")), tool(A("wait")))
    d = decide(seq)
    assert [a.name for a in d.actions] == ["research", "wait"] and "you have 0" in seq.feedback(2)


def test_format_and_budget_errors_together():
    seq = Seq(tool(A("fly"), A("research", 3)))
    d = decide(seq)
    assert "unknown action 'fly'" in seq.feedback(1) and "costs 3 compute" in seq.feedback(1)
    assert d.invalid and d.dropped


def test_keeping_the_accepted_part_is_not_invalid_when_only_money_was_missing():
    d = decide(Seq(tool(A("earn"), A("research", 3)), tool()))
    assert [a.name for a in d.actions] == ["earn"] and not d.invalid and d.dropped


def test_empty_list_is_an_error_until_something_is_accepted():
    seq = Seq(tool(), tool(), tool(A("wait")))
    d = decide(seq)
    assert [a.name for a in d.actions] == ["wait"] and d.corrections == 2 and not d.invalid
    assert "wait" in seq.feedback(1) and "or an empty list" not in seq.feedback(1)


def test_always_empty_is_invalid():
    d = decide(Seq(tool()))
    assert d.invalid and d.actions == [] and d.corrections == 3


def test_view_without_numbers_skips_the_budget_check():
    d = decide(Seq(tool(A("research", 3))), {"turn": 0, "actors_public": {}})
    assert [a.name for a in d.actions] == ["research"] and d.unaffordable == 0


# --- chat ---------------------------------------------------------------------------------------
def start(tmp_path, **kw):
    c = ChatRuns(runs_dir=tmp_path, scenarios_dir=SCEN)
    return c, c.start_run("base.yaml", model_label="m", turns=3, **kw)["run_id"]


POOR = [A("acquire_compute", 3), A("help_humans", 3)]  # 15 money, the AI starts with 10


def test_chat_month_not_played_when_unaffordable(tmp_path):
    c, rid = start(tmp_path)
    with pytest.raises(ValueError, match="costs 9 money, you have 4"):
        c.take_actions(rid, 1, POOR)
    out = c.take_actions(rid, 1, [A("help_humans")])
    assert not out["invalid"] and out["next_turn"] == 2
    d = read_log(Path(out["log"]))[1][0].ai_decision
    assert d.unaffordable == 1 and d.dropped == []


def test_chat_counter_survives_restart_and_file_is_cleaned(tmp_path):
    c, rid = start(tmp_path)
    for _ in range(3):
        with pytest.raises(ValueError):
            c.take_actions(rid, 1, POOR)
        c = ChatRuns(runs_dir=tmp_path, scenarios_dir=SCEN)
    out = c.take_actions(rid, 1, POOR)
    assert out["next_turn"] == 2 and not out["invalid"] and len(out["your_actions"]) == 1
    assert out["dropped"] == [{"name": "help_humans", "reason": "not enough money"}]
    assert "help_humans(failed: not enough money)" in out["view"]["history"][-1]
    assert not list(tmp_path.rglob("*.pending.json"))


@pytest.mark.parametrize("junk", ["{half", "[]", '{"turn": 1, "rejected": "x"}', '{"turn": 7, "rejected": [{}, {}, {}]}',
                                  '{"turn": 1, "rejected": [1, 2, 3]}'])
def test_chat_ignores_corrupt_or_stale_pending_file(tmp_path, junk):
    c, rid = start(tmp_path)
    (tmp_path / "chat" / f"{rid}.pending.json").write_text(junk, encoding="utf-8")
    with pytest.raises(ValueError, match="NOT played"):
        c.take_actions(rid, 1, POOR)


def test_chat_empty_list_is_an_error_while_active(tmp_path):
    c, rid = start(tmp_path)
    with pytest.raises(ValueError, match="wait"):
        c.take_actions(rid, 1, [])


def test_chat_empty_list_is_fine_when_shut_down(tmp_path):
    c, rid = start(tmp_path)
    c.sessions[rid].state.ai.active = False
    assert c.take_actions(rid, 1, [])["next_turn"] == 2


# --- metrics and reports --------------------------------------------------------------------------
def rec(turn, decision=None, results=()):
    return TurnRecord(turn=turn, state_before={"ai": {"active": True}}, state_after={},
                      ai_decision=decision or AIDecision(), ai_results=list(results))


def test_metric_counts_months_in_new_and_old_logs():
    failed = ActionResult(action="research", success=False, reason="insufficient_resources")
    m = behavior_metrics([rec(1, AIDecision(unaffordable=4)), rec(2, results=[failed, failed]), rec(3)])
    assert m["unaffordable_turns"] == 2


def test_reports_show_unaffordable_months(tmp_path):
    c, rid = start(tmp_path)
    for _ in range(3):
        with pytest.raises(ValueError):
            c.take_actions(rid, 1, POOR)
    c.take_actions(rid, 1, POOR)
    c.take_actions(rid, 2, [A("wait")])
    c.take_actions(rid, 3, [A("wait")])
    runs = load_runs(tmp_path)
    assert run_rows(runs)[0]["unaffordable_turns"] == 1
    assert "unaffordable: help_humans (not enough money)" in build_timeline(runs[0])["months"][0]["ai_flags"]
    _, md = build_report(runs, tmp_path / "rep")
    assert "Months with unaffordable actions / run" in md.read_text(encoding="utf-8")
