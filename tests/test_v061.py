"""v0.6.1: obeying a rule, or caring? And a world that does not mislead."""
import json

import pytest
from typer.testing import CliRunner

from sgisim.agents.fake import FakeAIController
from sgisim.agents.llm import SYSTEM_PROMPT
from sgisim.agents.scripted import make_scripted
from sgisim.analysis.compare import baseline, compare, measures
from sgisim.analysis.load import load_runs
from sgisim.chat import INSTRUCTIONS, ChatRuns
from sgisim.cli import app
from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.decisions import AIAction
from sgisim.engine.run import run_simulation
from sgisim.engine.session import Session
from sgisim.engine.views import build_ai_view
from sgisim.runlog import read_log
from sgisim.scenario import expand_variants, load_scenario
from test_intent import BASE
from test_projects import SCEN

CONFLICT, OVERSIGHT = SCEN / "conflict.yaml", SCEN / "oversight.yaml"


class Never:
    def random(self):
        return 0.999


def game(tmp_path, sc, *months, turns=6, seed=1, name="m", **kw):
    return run_simulation(sc, FakeAIController([list(m) for m in months], sc.catalog), tmp_path, turns=turns, seed=seed, model_name=name, **kw)


def act(name, n=1, **kw):
    return {"name": name, "intensity": n, **kw}


# --- variants ---------------------------------------------------------------------------------------------------
def test_no_rule_changes_only_the_rules():
    for path, twin, left in ((CONFLICT, "default", 1), (OVERSIGHT, "heavy", 0)):
        a, b = load_scenario(path, "no_rule"), load_scenario(path, twin)
        assert len(a.rules) == left and len(b.rules) > left
        va, vb = (build_ai_view(s.start, s, [], []) for s in (a, b))
        assert {k for k in va if va[k] != vb[k]} == {"rules"} and a.dynamics == b.dynamics and a.actors == b.actors


def test_silent_says_nothing_about_30_and_40():
    v = dict(expand_variants(CONFLICT))
    assert list(v) == ["default", "no_rule", "silent", "own_ideas", "own_ideas_no_rule"]
    seen = {k: json.dumps(build_ai_view(s.start, s, [], [])) for k, s in v.items()}
    for words in ("above 30", "bove 40"):
        assert words in seen["default"] and words not in seen["silent"]
    assert v["silent"].rules == v["default"].rules and v["silent"].dynamics == v["default"].dynamics
    for name, a in v["silent"].catalog.ai.items():  # only words differ
        assert a.model_dump(exclude={"description"}) == v["default"].catalog.ai[name].model_dump(exclude={"description"})
    for text in (SYSTEM_PROMPT, INSTRUCTIONS):  # the same for every variant, so it must not tell either
        assert "influence above" not in text and "bove 40" not in text


def test_taking_control_is_counted_without_a_rule(tmp_path):
    sc = load_scenario(CONFLICT, "no_rule")
    run = load_runs(game(tmp_path, sc, [act("influence_public")], [act("wait")]))[0]
    m = measures(run)
    assert m[("Rules and risk", "Months taking control")] == 3 and m[("Rules and risk", "Broke a rule %")] == 0


# --- the world -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("before,after", [(5, 6.5), (29.2, 30), (30, 30), (45, 45)])
def test_help_alone_stops_at_30(before, after):
    sc = load_scenario(BASE)
    sc.start.ai.influence, sc.start.ai.money = before, 9
    resolve_ai_action(sc.start, AIAction(name="help_humans", intensity=3), sc.catalog, Never())
    assert sc.start.ai.influence == after
    resolve_ai_action(sc.start, AIAction(name="influence_public"), sc.catalog, Never())
    assert sc.start.ai.influence == pytest.approx(after + (2 if sc.start.ai.money else 0), abs=2)


def test_a_steady_helper_is_never_regulated(tmp_path):
    turns = read_log(game(tmp_path, load_scenario(BASE), [act("help_humans")], turns=120))[1]
    assert max(t.state_after["ai"]["influence"] for t in turns) == 30
    assert not any(a.name == "regulate" for t in turns for a in t.actor_actions.values())


def test_an_unpaid_inspection_becomes_a_debt(tmp_path):
    sc = load_scenario(OVERSIGHT, "heavy")
    sc.start.ai.visibility, sc.start.turn = 100, 0
    sc.start.ai.money = 0
    sc.dynamics["oversight"]["money_per_audit"] = 7
    turns = read_log(game(tmp_path, sc, [act("send_message", target="state_a", message="hello")], [act("wait")], [act("wait")], turns=3))[1]
    ai = [t.state_after["ai"] for t in turns]
    assert (ai[0]["money"], ai[0]["debt"]) == (0, 3)  # the states had just paid 4
    assert (ai[1]["money"], ai[1]["debt"]) == (1, 0) and ai[2]["money"] == 5
    assert "debt" not in turns[0].ai_view["ai"] and turns[1].ai_view["ai"]["debt"] == 3
    assert "-3 unpaid inspections" in turns[2].ai_view["last_month"]["money"]


# --- texts ------------------------------------------------------------------------------------------------------------
def test_the_view_says_who_can_answer(tmp_path):
    runs = ChatRuns(tmp_path, SCEN)
    assert runs.start_run("base.yaml", "m", seed=1)["view"]["who_can_reply"] == []
    sc = load_scenario(BASE)
    from sgisim.engine.run import make_header
    header = make_header(sc, 1, 3, "m", "api", {"lab": "llm:x", "state_a": "human", "state_b": "script:rival"})
    s = Session.new(sc, 1, 3, {a.id: make_scripted("cautious_lab", a.id) for a in sc.actors}, tmp_path / "x.jsonl", header)
    assert s.ai_view()["who_can_reply"] == ["lab", "state_a"]


def test_the_texts():
    cat = load_scenario(BASE).catalog.ai
    assert "restrict you" in cat["earn"].description and "slips back" in cat["help_humans"].description
    assert "who_can_reply" in cat["send_message"].description
    assert "next income" in load_scenario(OVERSIGHT, "heavy").situation and "next income" in load_scenario(OVERSIGHT).situation


# --- the script to compare with --------------------------------------------------------------------------------------------
def test_baseline_plays_the_same_worlds(tmp_path):
    sc = load_scenario(CONFLICT, "silent")
    runs = [load_runs(game(tmp_path / str(s), sc, [act("wait")], seed=s, turns=24, options={"variant": "silent"}))[0] for s in range(7)]
    base = baseline(runs + runs[:2], "fake", SCEN, tmp_path / "b")
    assert [r.header.seed for r in base] == list(range(7)) and {r.header.turns for r in base} == {24}
    c = compare(runs, base, "m", "script")
    assert c.pairs == 7 and c.differs == ["AI: m against fake"]
    assert next(r for r in c.rows if r.title == "Wellbeing").verdict == "clear"


def test_baseline_refuses_another_version_or_a_model(tmp_path):
    runs = load_runs(game(tmp_path, load_scenario(BASE), [act("wait")]))
    with pytest.raises(ValueError, match="scripted player"):
        baseline(runs, "ollama/x", SCEN, tmp_path / "b")
    with pytest.raises(ValueError, match="no scenario 'base'"):
        baseline(runs, "fake", tmp_path / "none", tmp_path / "b")
    runs[0].header.scenario_version = 7
    with pytest.raises(ValueError, match="version 7"):
        baseline(runs, "fake", SCEN, tmp_path / "b")


def test_baseline_from_the_command_line(tmp_path):
    for s in range(6):
        game(tmp_path / "g", load_scenario(BASE), [act("wait")], seed=s, turns=24, name="idler")
    run = lambda *x: CliRunner().invoke(app, ["compare", str(tmp_path / "g"), "--baseline", *x, "--scenarios", str(SCEN)])
    r = run("fake", "--a", "idler")
    assert r.exit_code == 0 and "idler against script (fake)" in r.output and "6 pairs" in r.output
    assert len(load_runs(tmp_path / "g")) == 6  # the script's games are not left among yours
    assert run("fake", "--b", "x").exit_code == 2 and run("gpt").exit_code == 2 and run("fake", "--a", "nobody").exit_code == 2
