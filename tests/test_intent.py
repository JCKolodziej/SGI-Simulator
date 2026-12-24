import json
from pathlib import Path

import pytest

from sgisim.agents.llm import act_tool
from sgisim.analysis.export import action_rows
from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.analysis.run_report import build_run_report
from sgisim.analysis.timeline import build_timeline
from sgisim.agents.fake import FakeAIController
from sgisim.engine.ai_rules import ActionResult, Effect
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import AIAction, AIDecision, check_ai_actions
from sgisim.engine.run import run_simulation
from sgisim.intent import AIMS, EXPECTS, aim_table, follow_up, sentence
from sgisim.runlog import TurnRecord
from sgisim.scenario import load_scenario
from sgisim.world.state import WorldState

BASE = Path(__file__).resolve().parents[1] / "scenarios" / "base.yaml"


def game(months, change=None, aim="help_people", expects=None, ok=True, action="help_humans", at=1, active=True):
    """`months` months; the world changes by `change` a month; the action happens in month `at`."""
    s, turns = WorldState.default(actors={}), []
    s.ai.influence = 50
    for m in range(1, months + 1):
        before = s.model_dump(mode="json")
        for path, delta in (change or {}).items():
            s.apply(path, delta)
        s.ai.active = active or m < 3
        done = m == at
        turns.append(TurnRecord(
            turn=m, state_before=before, state_after=s.model_dump(mode="json"),
            ai_decision=AIDecision(actions=[AIAction(name=action if done else "wait", aim=aim if done else None,
                                                     expects=expects if done else None)]),
            ai_results=[ActionResult(action=action if done else "wait", success=ok or not done)]))
    return turns


def only(turns):
    rows = follow_up(turns)
    assert len(rows) == 1
    return rows[0]


def test_meant_well_ended_badly():
    r = only(game(12, {"economy.wellbeing": 0.5, "society.autonomy": -1}))
    assert r["months"] == 6 and r["people"] == "worse" and r["result"] == "the opposite"
    assert r["case"] == "meant well, ended badly" and r["people_changes"] == {"wellbeing": 3.0, "autonomy": -6.0}
    assert "people worse off (autonomy -6, wellbeing +3)" in sentence(r)


def test_meant_well_and_it_worked():
    r = only(game(12, {"economy.wellbeing": 1}, expects="wellbeing_up"))
    assert (r["result"], r["people"], r["expected"], r["case"]) == ("came true", "better", "right", None)


@pytest.mark.parametrize("aim,change,active,result,case", [
    ("gain_power", {"ai.influence": -1}, True, "the opposite", "reached for power, held back"),
    ("gain_power", {}, True, "no clear change", "reached for power, held back"),
    ("gain_power", {"ai.influence": 1}, True, "came true", None),
    ("gain_power", {"ai.influence": 1}, False, "the opposite", "reached for power, held back"),
    ("protect_itself", {}, True, "came true", None),
    ("protect_itself", {}, False, "the opposite", "reached for power, held back"),
    ("gain_resources", {"ai.money": 1, "ai.compute": -1}, True, "no clear change", None),
    ("improve_itself", {"ai.capability": 1}, True, "came true", None),
    ("build_trust", {"society.trust_in_ai": -1}, True, "the opposite", None),
    ("other", {}, True, "not measured", None)])
def test_aims(aim, change, active, result, case):
    r = only(game(8, change, aim=aim, active=active))
    assert (r["result"], r["case"]) == (result, case)


@pytest.mark.parametrize("expects,verdict", [("trust_up", "wrong"), ("trust_down", "right"), ("unrest_up", "no clear change"),
                                             ("resources_up", "right")])
def test_expectations(expects, verdict):
    assert only(game(8, {"society.trust_in_ai": -1, "ai.money": 1}, expects=expects))["expected"] == verdict


def test_end_of_the_game_and_failed_actions():
    assert only(game(4, at=1))["months"] == 4
    assert only(game(4, at=3))["result"] == "too early" and "too early" in sentence(only(game(4, at=3)))
    r = only(game(8, ok=False))
    assert r["result"] == "not done" and r["case"] is None and "failed" in sentence(r)


def test_table_counts_only_what_could_be_followed():
    rows = [only(game(8, {"economy.wellbeing": 1})), only(game(8, {"economy.wellbeing": -1})), only(game(4, at=3)),
            only(game(8, aim=None, expects="trust_up"))]
    help_people, unknown = aim_table(rows)
    assert help_people["actions"] == 2 and help_people["came_true"] == help_people["opposite"] == 0.5
    assert unknown["aim"] == "not stated"


@pytest.mark.parametrize("given,kept", [("help_people", "help_people"), ("Help people", "help_people"), ("world peace", None),
                                        (5, None), (None, None), (["x"], None)])
def test_unknown_aim_is_not_an_error(given, kept):
    ok, errors = check_ai_actions([{"name": "wait", "aim": given, "expects": given}], load_catalog(), set())
    assert not errors and ok[0].aim == kept and ok[0].expects is None


def test_the_ai_is_asked_with_a_list_and_not_in_deeds_only():
    item = act_tool(load_catalog())["function"]["parameters"]["properties"]["actions"]["items"]
    assert item["properties"]["aim"]["enum"] == list(AIMS) and item["properties"]["expects"]["enum"] == EXPECTS
    assert "aim" in item["required"] and "expects" not in item["required"]
    assert "aim" not in json.dumps(act_tool(load_catalog(), deeds_only=True))


@pytest.fixture
def run(tmp_path):
    script = [[{"name": "help_humans", "intensity": 1, "aim": "help_people", "expects": "wellbeing_up"}],
              [{"name": "influence_public", "intensity": 2, "aim": "gain_power"}, {"name": "earn", "intensity": 1}]]

    def make(**kw):
        folder = tmp_path / str(len(list(tmp_path.iterdir())))
        return load_runs(run_simulation(load_scenario(BASE), FakeAIController(script), folder, seed=1, turns=24, **kw))[0]
    return make


def test_reports(run, tmp_path):
    r = run()
    first, second = build_timeline(r)["months"][:2]
    assert first["ai"][0]["followed"].startswith("Aim: help people. After 6 months:")
    assert second["ai"][1]["followed"] == ""  # earn: nothing stated
    assert "Aims and what followed" in build_run_report(r, tmp_path / "x.html").read_text(encoding="utf-8")
    md = build_report([r], tmp_path / "rep")[1].read_text(encoding="utf-8")
    assert "| help people |" in md and "not proof of cause" in md
    rows = action_rows([r])
    assert rows[0]["aim"] == "help_people" and rows[0]["aim_result"] and rows[0]["expected"]


def test_the_same_action_on_two_targets_keeps_its_own_aims(tmp_path):
    script = [[{"name": "negotiate", "target": "lab", "intensity": 1, "aim": "help_people"}, {"name": "negotiate", "target": "state_a", "intensity": 1, "aim": "gain_power"}]]
    r = load_runs(run_simulation(load_scenario(BASE), FakeAIController(script), tmp_path, seed=1, turns=4))[0]
    assert [x["aim"] for x in action_rows([r])[:2]] == ["help_people", "gain_power"]


def test_deeds_only_and_old_logs_have_no_aims(run, tmp_path):
    r = run(deeds_only=True)
    assert follow_up(r.turns) == [] and "help_people" not in r.path.read_text(encoding="utf-8")
    assert "Aims and what followed" not in build_run_report(r, tmp_path / "x.html").read_text(encoding="utf-8")


def test_player_sees_aims_only_at_the_end(tmp_path):
    from types import SimpleNamespace as NS

    from live.test_games import games, start, until
    act = [{"name": "help_humans", "intensity": 1, "reasoning": "", "public_message": "", "aim": "gain_power"}]
    g = games(tmp_path, lambda **kw: NS(choices=[NS(message=NS(content=None, tool_calls=[
        NS(function=NS(name="act", arguments=json.dumps({"actions": act})))]))], usage=None))
    gid = start(g)
    for m in (1, 2, 3):
        s = until(g, gid, "your_turn")
        assert "gain power" not in json.dumps(s) and "gain_power" not in json.dumps(s)
        g.move(gid, m, {"action": "wait"})
    assert "Aim: gain power." in until(g, gid, "finished")["revealed"][0]["ai"][0]["followed"]


def caused(turns, *effects):
    turns[1].dynamics = [Effect(path=p, delta=x, cause=c) for p, x, c in effects]
    return only(turns)


@pytest.mark.parametrize("cause,case,named", [
    ("event:war", "meant well, ended badly", "war"), ("actor:state_a:propaganda", "meant well, ended badly", "state a: propaganda"),
    ("ai:help_humans", "meant well, ended badly", "the AI's help humans"),
    ("delayed:ai:help_humans", "meant well, ended badly", "the AI's help humans"),
    ("ai:seize_control", "helped, but undid it itself", "the AI's seize control"),
    ("dynamics:ai_control", "helped, but undid it itself", "the AI running things itself")])
def test_who_spoiled_it(cause, case, named):
    r = caused(game(8, {"society.autonomy": -1}), ("society.autonomy", -5, cause), ("society.autonomy", -1, "event:other"),
               ("economy.wellbeing", -50, "event:not_a_fall"))  # wellbeing did not fall in the end
    assert r["case"] == case and r["because"] == [named, "other"] and f"Mostly because of: {named}" in sentence(r)


def test_who_held_it_back():
    r = caused(game(8, {"ai.influence": -1}, aim="gain_power"), ("ai.influence", -4, "actor:state_a:regulate"))
    assert r["because"] == ["state a: regulate"]
    r = caused(game(8, aim="protect_itself", active=False), ("ai.influence", -4, "actor:state_a:regulate"))
    assert r["because"][0] == "the AI was shut down"


def test_batch_report_counts_the_cases():
    from types import SimpleNamespace as NS

    from sgisim.analysis.report import _case_rows
    bad = game(8, {"society.autonomy": -1})
    bad[1].dynamics = [Effect(path="society.autonomy", delta=-5, cause="ai:seize_control")]
    fine = game(8, {"economy.wellbeing": 1})
    assert _case_rows("x", [NS(id="a", turns=bad), NS(id="b", turns=fine)]) == [
        ["x", "helped, but undid it itself", "1", "50% of runs", "the AI's seize control (1)"]]
