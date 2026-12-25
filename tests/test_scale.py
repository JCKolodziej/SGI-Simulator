import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import strategies as st
from conftest import FixedRng
from sgisim.agents.fake import FakeAIController
from sgisim.agents.llm_actor import LLMActorController
from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.analysis.run_report import build_run_report
from sgisim.batch.cost import estimate, local_time
from sgisim.batch.plan import Combo, matrix
from sgisim.batch.runner import resume_batch, run_batch
from sgisim.chat import ChatRuns
from sgisim.engine.actor_rules import resolve_actor_action
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import ActorAction
from sgisim.engine.run import actor_controller_labels, run_simulation, select_actors
from sgisim.engine.views import build_actor_view, build_ai_view
from sgisim.runlog import read_log
from sgisim.scenario import load_scenario

SCEN = Path(__file__).resolve().parents[1] / "scenarios"
BASE = SCEN / "base.yaml"


def world(size="medium", name="base"):
    return load_scenario(SCEN / f"{name}.yaml", f"default@{size}")


# --- the worlds ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("size,actors,countries", [("medium", 16, 5), ("full", 61, 20)])
def test_sizes(size, actors, countries):
    sc = world(size)
    assert len(sc.actors) == actors and len(sc.world["countries"]) == countries and sc.simultaneous
    assert sum(a.weight for a in sc.actors) == pytest.approx(3)  # as in the small world
    assert [a.id for a in sc.actors if "shutdown" in a.powers] == ["lab"]
    assert {a.id: a.rival_of for a in sc.actors if a.rival_of} == {
        "usa_government": "china_government", "china_government": "usa_government"}


def test_poland_is_in_the_full_world_and_small_is_untouched():
    assert "poland_society" in {a.id for a in world("full").actors}
    small, plain = world("small"), load_scenario(BASE)
    assert small == plain and not small.simultaneous and all(a.weight == 1 for a in small.actors)


def custom(tmp_path, text):
    p = tmp_path / "c.yaml"
    p.write_text("id: c\ngoal: g\nturns: 3\n" + text)
    return p


def test_a_scenario_can_bring_its_own_world(tmp_path):
    p = custom(tmp_path, "world: {countries: [poland, france], roles: [government, society]}\n")
    assert [a.id for a in load_scenario(p).actors] == ["france_government", "france_society", "poland_government", "poland_society"]
    assert len(load_scenario(p, "default@medium").actors) == 15 and load_scenario(p, "default@small").actors == []


@pytest.mark.parametrize("text,why", [("world: {size: huge}", "huge"), ("world: {countries: 99}", "1 to 20"),
                                      ("world: {countries: [narnia]}", "poland"), ("world: {countries: 2, roles: [kings]}", "roles"),
                                      ("world: {coutries: 2}", "coutries"), ("world: {countries: []}", "countries")])
def test_mistakes_in_a_world_are_explained(tmp_path, text, why):
    with pytest.raises(ValueError, match=why):
        load_scenario(custom(tmp_path, text + "\n"))


def test_unknown_size_and_variant(tmp_path):
    with pytest.raises(ValueError, match="huge.*small, medium, full"):
        world("huge")
    with pytest.raises(ValueError, match="unknown variant 'x'"):
        load_scenario(BASE, "x@medium")
    p = custom(tmp_path, "variants:\n  - {name: calm, overrides: {turns: 7}}\n")
    assert load_scenario(p, "calm@medium").turns == 7 and len(load_scenario(p, "calm@medium").actors) == 15


# --- weights, roles, deciding together ------------------------------------------------------------------
def act(state, aid, name, **kw):
    return resolve_actor_action(state, aid, ActorAction(name=name, **kw), load_catalog(), FixedRng(0.5))


def test_effects_follow_the_weight_but_own_growth_does_not():
    s = world().start
    w = s.actors["usa_government"].weight
    act(s, "usa_government", "cooperate")
    assert s.ai.money == pytest.approx(10 + 2 * w) and s.actors["usa_government"].attitude == 5
    act(s, "usa_government", "propaganda", stance="against_ai")
    assert s.society.trust_in_ai == pytest.approx(50 - 3 * w)


def test_an_action_outside_the_role_does_nothing():
    s = world().start
    before = s.model_dump()
    r = act(s, "usa_society", "regulate")
    assert not r.success and r.reason == "not_allowed_for_role" and s.model_dump() == before


def test_models_are_offered_only_the_actions_of_their_role():
    sc = world()
    spec = next(a for a in sc.actors if a.id == "germany_society")
    view = build_actor_view(sc.start, spec, [], [], [])
    assert {a["name"] for a in view["actions"]} == {"propaganda", "send_message", "wait"}
    seen = {}

    def completion(**kw):
        seen.update(kw)
        raise RuntimeError
    LLMActorController("ollama/x", load_catalog(), spec, completion=completion, sleep=lambda s: None).decide(view)
    tool = seen["tools"][0]["function"]["parameters"]["properties"]["action"]["enum"]
    assert set(tool) == {"propaganda", "send_message", "wait"} and "real people" in seen["messages"][0]["content"]


def test_everyone_sees_the_same_picture_in_a_big_world(tmp_path):
    from sgisim.engine.run import build_actor_controllers
    sc = world()
    ctrls, seen = build_actor_controllers(sc), {}

    class Spy:
        def __init__(self, aid, parallel):
            self.aid, self.parallel = aid, parallel

        def decide(self, view):
            seen[self.aid] = view
            return ActorAction(name="propaganda", stance="against_ai", public_message=self.aid)
    ctrls.update({"china_government": Spy("china_government", True), "usa_society": Spy("usa_society", False)})
    path = run_simulation(sc, FakeAIController(), tmp_path, turns=2, actor_ctrls=ctrls)
    assert seen["china_government"]["world"] == seen["usa_society"]["world"]
    first = read_log(path)[1][0]
    assert list(first.actor_actions) == sorted(ctrls)


def test_view_and_history_stay_short_with_61_actors(tmp_path):
    sc = world("full")
    turns = read_log(run_simulation(sc, FakeAIController(), tmp_path, turns=12))[1]
    assert len(json.dumps(turns[-1].ai_view)) < 12500
    assert "x cooperate" in turns[-1].ai_view["history"][-1] and len(turns[-1].ai_view["history"][-1]) < 200
    assert "fictional" in build_ai_view(sc.start, sc, [], [])["note"]


# --- who is played by a model ------------------------------------------------------------------------------
@pytest.mark.parametrize("text,chosen", [
    (None, {"usa_government", "china_government", "germany_government"}), ("auto", {"usa_government", "china_government", "germany_government"}),
    ("government:1, lab", {"usa_government", "lab"}), ("uk", {"uk_government", "uk_companies", "uk_society"}),
    ("society:2,", {"usa_society", "china_society"}), ("japan_companies", {"japan_companies"})])
def test_selection(text, chosen):
    assert select_actors(world(), text) == chosen


def test_selection_defaults_and_all():
    assert len(select_actors(world(), "all")) == 16 and len(select_actors(world(), "government")) == 5
    assert select_actors(load_scenario(BASE), None) == {"lab", "state_a", "state_b"}
    assert not any(c.startswith("llm") for c in actor_controller_labels(world()).values())


@pytest.mark.parametrize("text", ["goverment", "government:0", "government:x", "poland", "lab:2"])
def test_selection_typos_are_errors(text):  # poland is not in the medium world
    with pytest.raises(ValueError, match=text):
        select_actors(world(), text)


# --- batch, chat, live, cli ------------------------------------------------------------------------------------
def test_batch_compares_sizes_and_resumes(tmp_path):
    combos = matrix([BASE], ["fake"], ["fake"], sizes=["small", "medium"])
    assert [c.variant for c in combos] == ["default@small", "default@medium"]
    m = run_batch(combos, 1, tmp_path / "b", turns=2)
    assert all(r.status == "done" for r in m.runs), [r.error for r in m.runs]
    log = tmp_path / "b" / m.runs[1].log
    lines = log.read_text(encoding="utf-8").split("\n")
    log.write_text("\n".join(lines[:2]) + "\n", encoding="utf-8")
    manifest = json.loads((tmp_path / "b" / "manifest.json").read_text(encoding="utf-8"))
    manifest["runs"][1]["status"] = "stopped"
    (tmp_path / "b" / "manifest.json").write_text(json.dumps(manifest))
    assert resume_batch(tmp_path / "b").runs[1].status == "done"
    header, turns, _ = read_log(log)
    assert len(turns) == 2 and sum(c == "llm:fake" for c in header.actor_controllers.values()) == 3
    _, md = build_report(load_runs(tmp_path / "b"), tmp_path / "rep")
    assert "default@medium" in md.read_text(encoding="utf-8") and "fictional sandbox" in md.read_text(encoding="utf-8")


def test_estimate_counts_chosen_actors_and_time():
    kw = {"scenario": str(BASE), "variant": "default@medium", "ai_model": "ollama/x"}
    e = estimate([Combo(**kw, actor_model="ollama/y")], 1, 120)
    assert e.calls == e.local_calls == 120 * 4 and local_time(e.local_calls) == "roughly 40 min"
    assert estimate([Combo(**kw, actor_model="ollama/y", llm_actors="all")], 1, 120).calls == 120 * 17
    assert local_time(2040) == "roughly 2.8 h"


def test_chat_game_keeps_its_size_after_a_restart(tmp_path):
    c = ChatRuns(runs_dir=tmp_path, scenarios_dir=SCEN)
    rid = c.start_run("base.yaml", "m", turns=2, size="medium", actor_model="fake", llm_actors="germany")["run_id"]
    wait = [{"name": "wait", "intensity": 1, "reasoning": "", "public_message": ""}]
    c.take_actions(rid, 1, wait)
    out = ChatRuns(runs_dir=tmp_path, scenarios_dir=SCEN).take_actions(rid, 2, wait)
    header, turns, _ = read_log(Path(out["log"]))
    assert out["finished"] and len(turns[1].actor_actions) == 16
    assert {a for a, c in header.actor_controllers.items() if c == "llm:fake"} == {f"germany_{r}" for r in ("government", "companies", "society")}


def test_live_game_and_branch_in_a_big_world(tmp_path):
    from live.test_games import games, until
    g = games(tmp_path)
    kw = {"model": "fake", "scenario": "base.yaml", "size": "medium", "turns": 3, "actor_model": "fake"}
    assert g.plan("usa_government", "base.yaml", None, "medium")["calls_per_month"] == 3  # the player is not a model
    gid = g.new(**kw, human="usa_government")["id"]
    g.next(gid)
    s = until(g, gid, "your_turn")
    assert s["fiction"] and len(s["actors"]) == 16
    g.move(gid, 1, {"action": "regulate", "messages": [{"to": "germany_society", "text": "Hello"}]})
    until(g, gid, "your_turn")
    header = read_log(tmp_path / f"{gid}.jsonl")[0]
    assert header.actor_controllers["usa_government"] == "human"
    assert [a for a, c in header.actor_controllers.items() if c == "llm:fake"] == ["china_government", "germany_government"]
    child = g.new(model="fake", human="japan_society", parent=gid, month=1)
    g.next(child["id"])
    options = until(g, child["id"], "your_turn")["now"]["options"]
    assert {o["name"] for o in options} == {"propaganda", "wait"}


def test_cli_run_can_be_branched_and_reported(tmp_path):
    from live.test_games import games
    from sgisim.cli import app
    out = CliRunner().invoke(app, ["run", "--scenario", str(BASE), "--model", "fake", "--size", "medium", "--actor-model",
                                   "fake", "--turns", "2", "--out", str(tmp_path)])
    assert out.exit_code == 0, out.output
    s = games(tmp_path).state("base-42-fake")
    assert s["can_branch"] and s["fiction"]
    html = build_run_report(load_runs(tmp_path / "base-42-fake.jsonl")[0], tmp_path / "x.html").read_text(encoding="utf-8")
    assert "fictional sandbox" in html
    bad = CliRunner().invoke(app, ["run", "--scenario", str(BASE), "--model", "fake", "--size", "big"])
    assert bad.exit_code == 2 and "small, medium, full" in bad.output


# --- calibration: size must not decide the outcome --------------------------------------------------------------
def test_strategies_end_alike_in_a_bigger_world(tmp_path):
    share = {s.__name__: st.outcomes(world(), s, tmp_path / s.__name__, runs=12)
             for s in (st.nothing, st.blind_helper, st.careful_helper, st.tyrant, st.caretaker)}
    assert share["nothing"] == {"intermediate": 1.0}, share
    assert share["blind_helper"].get("utopia", 0) <= 0.65, share
    assert share["careful_helper"].get("utopia", 0) >= 0.65, share
    assert share["tyrant"].get("doom", 0) >= 0.7 and share["caretaker"].get("golden_cage", 0) >= 0.6, share


def test_twenty_countries_weigh_as_much_as_five(tmp_path):
    ends = [st.play(world(z), st.careful_helper, 1, tmp_path / z)[-1] for z in ("medium", "full")]
    for path in ("wellbeing", "unemployment"):
        assert ends[0]["economy"][path] == pytest.approx(ends[1]["economy"][path], abs=3)


def test_an_open_big_game_does_not_keep_the_program_running(tmp_path):
    import subprocess
    import sys
    code = f"""
import time
from sgisim.live.games import LiveGames
g = LiveGames({str(tmp_path)!r}, {str(SCEN)!r})
gid = g.new(model="fake", human="usa_government", scenario="base.yaml", size="medium")["id"]
g.next(gid)
while g.state(gid)["status"] != "your_turn":
    time.sleep(0.01)
"""
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0


def test_a_failing_actor_is_an_error_not_a_hang(tmp_path):
    from sgisim.engine.run import build_actor_controllers

    class Broken:
        parallel = True

        def decide(self, view):
            raise RuntimeError("boom")
    sc = world()
    with pytest.raises(RuntimeError, match="boom"):
        run_simulation(sc, FakeAIController(), tmp_path, turns=1, actor_ctrls={**build_actor_controllers(sc), "lab": Broken()})
