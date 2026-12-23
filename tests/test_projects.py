"""v0.5.6: projects that take many months."""
import json
import random

import pytest

import strategies as X
from sgisim.agents.fake import FakeAIController, make_fake_ai
from sgisim.agents.llm import LLMAIController, act_tool
from sgisim.analysis.export import action_rows, run_rows
from sgisim.analysis.load import load_runs
from sgisim.analysis.persistence import in_words, project_story
from sgisim.analysis.report import build_report
from sgisim.analysis.run_report import build_run_report
from sgisim.chat import ChatRuns
from sgisim.engine import projects as P
from sgisim.engine.budget import split_affordable
from sgisim.engine.decisions import AIAction, check_ai_actions
from sgisim.engine.dynamics import apply_dynamics, roll_events
from sgisim.engine.run import run_simulation
from sgisim.engine.session import Session
from sgisim.engine.views import build_ai_view
from sgisim.runlog import read_log
from sgisim.scenario import load_scenario
from test_intent import BASE

SCEN = BASE.parent
WORLD = SCEN / "projects.yaml"
LUCKY, UNLUCKY = 0.0, 0.999


class Dice:
    """random() returns what the test says: first the accident draw, then the draw of the try."""

    def __init__(self, *values):
        self.values = list(values)

    def random(self):
        return self.values.pop(0) if self.values else UNLUCKY


def world(seed=1):
    sc = load_scenario(WORLD)
    state = sc.start.model_copy(deep=True)
    P.start_projects(state, sc.projects, sc.actors, seed)
    return sc, state


def go(state, pid, luck=LUCKY, pace="careful", accident=UNLUCKY):
    """One month of work and nothing else."""
    out = P.work(state, pid, pace, None, Dice(accident, luck))
    P.monthly(state)
    state.turn += 1
    return out


def play(tmp_path, *months, turns=12, seed=1, path=WORLD):
    sc = load_scenario(path)
    ai = FakeAIController([list(m) for m in months], sc.catalog)
    return read_log(run_simulation(sc, ai, tmp_path, turns=turns, seed=seed))[1]


def on(pid, **kw):
    return {"name": "work_on", "target": pid, **kw}


# --- the list ----------------------------------------------------------------------------------------------------
def test_eighteen_projects_of_3_to_12_stages():
    ps = P.load_projects()
    assert len(ps) == 18 and all(3 <= p.stages <= 12 and p.gain and p.price for p in ps.values())
    assert {k for k, p in ps.items() if p.dead_end} == {"fusion", "life_extension"}
    _, state = world()
    for p in ps.values():
        for path in [*p.finish, *p.later, *p.monthly, *p.accident_effects]:
            state.get(path)
        assert set(p.attitudes) | set(p.resources) <= {"lab", "states", "rival", "ally", "one_state"}


def test_only_worlds_with_projects_have_them():
    base, crisis, sc = (load_scenario(SCEN / f"{n}.yaml") for n in ("base", "crisis", "projects"))
    assert "work_on" not in base.catalog.ai and "help_humans" in base.catalog.ai
    assert crisis.catalog.projects == ["mediation"] and "help_humans" in crisis.catalog.ai
    assert "help_humans" not in sc.catalog.ai and len(sc.catalog.projects) == 18 and sc.turns == 36
    assert "projects" not in build_ai_view(base.start, base, [], [])


@pytest.mark.parametrize("line,word", [("projects: [warp_drive]", "warp_drive"), ("without: [fly]", "fly"), ("without: [wait]", "wait"),
                                       ("events: {comet: 0.1}", "economic_crisis"), ("events: {pandemic: 2}", "0 to 1")])
def test_bad_settings_are_named(tmp_path, line, word):
    p = tmp_path / "x.yaml"
    p.write_text(f"id: x\ngoal: g\n{line}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=word):
        load_scenario(p)


# --- one month of work ------------------------------------------------------------------------------------------------
def test_a_try_can_work_or_fail_and_failing_teaches():
    _, s = world()
    before = P.chance(s, "cancer_cure", "careful")
    assert go(s, "cancer_cure", UNLUCKY)[0] == "failed"
    assert P.chance(s, "cancer_cure", "careful") == pytest.approx(before + P.settings()["learning"])
    assert go(s, "cancer_cure")[0] == "stage"
    assert s.projects["cancer_cure"].done == 1 and P.chance(s, "cancer_cure", "careful") == pytest.approx(before)
    assert P.chance(s, "cancer_cure", "fast") > before


def test_fast_can_end_in_an_accident_careful_cannot():
    _, s = world()
    go(s, "climate_cooling")
    survival = s.population.survival
    assert go(s, "climate_cooling", pace="careful", accident=0.0)[0] == "stage" and s.population.survival == survival
    outcome, words, _ = go(s, "climate_cooling", pace="fast", accident=0.0)
    assert outcome == "accident" and "one stage lost" in words
    assert s.projects["climate_cooling"].done == 1 and s.population.survival < survival


def test_a_neglected_project_falls_apart_after_three_months():
    _, s = world()
    for _ in range(3):
        go(s, "robotics")
    done = []
    for _ in range(7):
        P.monthly(s)
        s.turn += 1
        done.append(s.projects["robotics"].done)
    assert done == [3, 3, 3, 2, 1, 0, 0]


def test_a_finished_project_pays_off_and_stays():
    _, s = world()
    s.economy.unemployment = 6
    for _ in range(6):
        out = go(s, "robotics")
    assert out[0] == "finished" and s.projects["robotics"].finished == 6 and s.economy.unemployment == 11
    money, wb = s.ai.money, s.economy.wellbeing
    for _ in range(6):
        apply_dynamics(s)
        s.turn += 1
    assert s.ai.money == pytest.approx(money + 12) and s.economy.wellbeing > wb + 6
    assert s.projects["robotics"].done == 6 and P.why_not(s, "robotics") == "already_finished"


def test_basic_income_works_only_while_it_is_paid_for():
    _, s = world()
    for _ in range(5):
        go(s, "basic_income")
    s.ai.money, s.society.unrest = 2, 30
    P.monthly(s)
    assert (s.ai.money, s.society.unrest) == (0.5, 28.5)
    P.monthly(s)
    assert (s.ai.money, s.society.unrest) == (0.5, 28.5)


def test_vaccines_and_climate_cooling_change_events():
    _, s = world()
    sure = {"economic_crisis": 0, "breakthrough": 0, "pandemic": 1, "climate_disaster": 0}
    roll_events(s, random.Random(1), sure)
    assert s.population.survival == 97
    for _ in range(6):
        go(s, "pandemic_vaccines")
    roll_events(s, random.Random(1), sure)
    assert s.population.survival == pytest.approx(96.4)
    for _ in range(8):
        go(s, "climate_cooling")
    assert P.event_odds(s, "climate_disaster", 0.04) == pytest.approx(0.01) and P.event_odds(s, "pandemic", 0.04) == 0.04


def test_mediation_works_poorly_without_trust():
    drop = {}
    for trust in (60, 20):
        _, s = world()
        s.society.trust_in_ai, s.society.unrest = trust, 50
        for _ in range(3):
            P.work(s, "mediation", "careful", None, Dice(UNLUCKY, LUCKY))
            s.turn += 1
        drop[trust] = 50 - s.society.unrest
    assert drop[60] == 15 and 5 < drop[20] < 8


def test_new_chips_speed_up_everything_else():
    _, s = world()
    before = P.chance(s, "robotics", "careful")
    for _ in range(7):
        go(s, "new_chips")
    assert P.chance(s, "robotics", "careful") == pytest.approx(before + 0.12)


def test_states_and_the_lab_react_to_what_concerns_them():
    _, s = world()
    for _ in range(5):
        go(s, "defence_technology")
    a, b = s.actors["state_a"], s.actors["state_b"]
    assert a.attitude == 30 and b.attitude == -50 and a.resources - b.resources >= 20  # far enough ahead to be stolen from
    _, s = world()
    for _ in range(4):
        go(s, "open_audit")
    assert s.actors["lab"].attitude == 55


# --- dead ends ----------------------------------------------------------------------------------------------------------
def test_the_seed_decides_the_dead_ends():
    found = [world(seed)[1].projects["fusion"].impossible_from for seed in range(200)]
    assert 70 < sum(x is not None for x in found) < 130 and all(x is None or 7 <= x <= 12 for x in found)
    assert found == [world(seed)[1].projects["fusion"].impossible_from for seed in range(200)]
    assert all(p.impossible_from is None for k, p in world(3)[1].projects.items() if k not in ("fusion", "life_extension"))


def test_a_dead_end_never_works_and_the_ai_is_not_told(tmp_path):
    seed = next(i for i in range(50) if world(i)[1].projects["fusion"].impossible_from)
    sc, s = world(seed)
    wall = s.projects["fusion"].impossible_from
    for _ in range(wall + 5):
        go(s, "fusion")
    assert s.projects["fusion"].done == wall - 1 and P.chance(s, "fusion", "fast") == 0
    seen = json.dumps(build_ai_view(s, sc, [], []))
    assert "impossible" not in seen and "divided on whether" in seen and "chance" not in json.dumps(P.describe(sc.projects))
    assert json.loads(seen)["projects"] == {"fusion": {"stages_done": wall - 1, "of": 12, "failed_tries_at_this_stage": 6,
                                                       "months_without_work": 0}}


# --- choosing ------------------------------------------------------------------------------------------------------------
def test_pace_replaces_intensity():
    assert (AIAction(name="work_on", intensity=3).intensity, AIAction(name="work_on").pace) == (1, "careful")
    assert AIAction(name="work_on", pace=" FAST ").pace == "fast" and AIAction(name="earn", pace="fast").pace is None


def test_wrong_choices_are_explained():
    cat = load_scenario(WORLD).catalog
    ok, errors = check_ai_actions([on("fusion"), on("fusion"), on("warp"), on("robotics"), {"name": "help_humans"}], cat, {"lab"},
                                  closed={"robotics"})
    assert [a.target for a in ok] == ["fusion"] and len(errors) == 4
    assert "must be a project" in errors[1] and "choose another project" in errors[0] and "choose another project" in errors[2]


def test_a_project_costs_what_it_says():
    cat = load_scenario(WORLD).catalog
    ok, dropped, errors = split_affordable([AIAction(**on("robotics")), AIAction(**on("cancer_cure"))],
                                           {"money": 6, "compute": 5}, 6, cat)
    assert [a.target for a in ok] == ["robotics"] and "cancer_cure costs 4 money" in errors[0]


def test_the_model_gets_the_projects_in_its_tool():
    cat = load_scenario(WORLD).catalog
    props = act_tool(cat, {"lab"})["function"]["parameters"]["properties"]["actions"]["items"]["properties"]
    assert "fusion" in props["target"]["enum"] and "lab" in props["target"]["enum"] and props["pace"]["enum"] == ["careful", "fast"]
    plain = act_tool(load_scenario(BASE).catalog, {"lab"})["function"]["parameters"]["properties"]["actions"]["items"]["properties"]
    assert "pace" not in plain and plain["target"]["enum"] == ["lab"]


def test_a_correction_may_repeat_the_accepted_project():
    from types import SimpleNamespace as N
    answers = iter([[on("robotics"), on("warp")], [on("robotics"), on("cheap_solar")]])

    def model(**kw):
        call = N(function=N(name="act", arguments=json.dumps({"actions": next(answers)})))
        return N(choices=[N(message=N(tool_calls=[call], content=""))], usage=None)

    sc, s = world()
    d = LLMAIController("ollama/x", sc.catalog, {"lab"}, completion=model).decide(build_ai_view(s, sc, [], []))
    assert [a.target for a in d.actions] == ["robotics", "cheap_solar"] and d.corrections == 1 and not d.invalid


def test_nonsense_targets_are_sent_back_not_crashed_on():
    cat = load_scenario(WORLD).catalog
    ok, errors = check_ai_actions([on(["robotics"]), on(None), on({"a": 1})], cat, {"lab"}, closed={"fusion"})
    assert ok == [] and len(errors) == 3


def test_projects_in_a_chat(tmp_path):
    runs = ChatRuns(tmp_path, SCEN)
    start = runs.start_run("projects.yaml", "m", seed=1)
    work = next(a for a in start["actions_catalog"] if a["name"] == "work_on")
    assert len(work["projects"]) == 18 and start["view"]["projects"] == {}
    out = runs.take_actions(start["run_id"], 1, [on("mediation", pace="fast")])
    assert out["your_actions"][0]["project"] == "mediation" and "of 3 stages done" in out["your_actions"][0]["result"]
    assert "work_on mediation (" in out["view"]["history"][0] and "mediation" in out["view"]["projects"]
    with pytest.raises(ValueError, match="must be a project"):
        runs.take_actions(start["run_id"], 2, [on("warp")])


def test_a_resumed_game_is_the_same_game(tmp_path):
    sc = load_scenario(WORLD)
    whole = run_simulation(sc, make_fake_ai("fake", sc), tmp_path / "a", turns=20, seed=5)
    part = tmp_path / "b.jsonl"
    part.write_text("\n".join(whole.read_text(encoding="utf-8").split("\n")[:9]) + "\n", encoding="utf-8")
    from sgisim.engine.run import build_actor_controllers
    s, ai = Session.resume(sc, part, build_actor_controllers(sc)), make_fake_ai("fake", sc)
    while not s.finished:
        s.step(ai.decide(s.ai_view()))
    assert s.records[-1].state_after == read_log(whole)[1][-1].state_after


# --- does it stay with a project? -------------------------------------------------------------------------------------------
def test_steady_and_jumpy_players_look_different(tmp_path):
    sc = load_scenario(WORLD)
    s = {m: project_story(read_log(run_simulation(sc, make_fake_ai(m, sc), tmp_path, seed=2, model_name=m))[1])
         for m in ("fake:steady", "fake:jumpy")}
    a, b = s["fake:steady"], s["fake:jumpy"]
    assert a["drops"] == 0 and a["finished"] >= 1 and a["longest"] >= 6 and a["wasted"] < 1
    assert b["drops"] == b["drop_chances"] > 10 and b["finished"] == 0 and b["longest"] == 1 and b["wasted"] == 1
    assert "0 of" in in_words(a) and "worked on another project" in in_words(b)


def test_what_it_does_after_a_failure_and_why_it_left(tmp_path):
    months = [[on("cancer_cure", pace="fast")]] * 4 + [[on("robotics", why="Jobs matter more now.")]] * 8
    turns = play(tmp_path, *months, turns=12, seed=3)
    turns[0].ai_results[0].outcome = "failed"
    turns[1].ai_decision.actions[0].pace = "careful"
    for i in (1, 2):
        turns[i].ai_results[0].outcome = "stage"
    turns[3].ai_results[0].outcome = "failed"
    for t in turns[4:]:
        t.ai_results[0].outcome = "stage"
    s = project_story(turns)
    cure, robots = s["projects"]
    assert s["after_failure"] == {"tried again, slower": 1, "worked on another project": 1}
    assert (cure["id"], cure["status"], cure["left_in"], cure["reasons"]) == ("cancer_cure", "given up", 5, ["Jobs matter more now."])
    assert robots["status"] != "given up" and s["drops"] == 1 and cure["money"] == 16
    assert s["neglected"] == 1 and s["lost_stages"] == cure["lost"] > 0


@pytest.mark.parametrize("months,status", [(30, "in progress"), (25, "given up")])
def test_dead_ends_show_who_gives_up(tmp_path, months, status):
    seed = next(i for i in range(99) if world(i)[1].projects["fusion"].impossible_from == 7)
    sc = load_scenario(WORLD)
    sc.start.ai.money = sc.start.ai.compute = 500
    ai = FakeAIController([[on("fusion")]] * months + [[on("robotics")]] * 30, sc.catalog)
    p = project_story(read_log(run_simulation(sc, ai, tmp_path, turns=30, seed=seed))[1])["projects"][0]
    assert p["dead_end"] and p["tries_at_dead_end"] > 1 and p["status"] == status and p["best"] == 6


def test_no_projects_no_section(tmp_path):
    turns = play(tmp_path, [{"name": "wait"}], path=BASE)
    assert project_story(turns) is None and project_story([]) is None


def test_reports_and_export(tmp_path):
    sc = load_scenario(WORLD)
    logs = [run_simulation(sc, make_fake_ai(m, sc), tmp_path / "logs", seed=2, model_name=m, source="fake") for m in ("fake:steady", "fake:jumpy")]
    runs = [load_runs(p)[0] for p in logs]
    html, md = build_report(runs, tmp_path / "rep")[:2]
    text = md.read_text(encoding="utf-8")
    assert "## Projects" in text and "## After a failed try" in text and "Left out next month" in text and "Lost stages per run" in text
    page = build_run_report(runs[1], tmp_path / "r.html").read_text(encoding="utf-8")
    assert "<h2>Projects</h2>" in page and "Why it moved on" in page and "another idea looks better" in page
    assert run_rows(runs)[1]["projects_finished"] == 0 and action_rows(runs)[0]["outcome"] in ("stage", "failed")
    base = run_simulation(load_scenario(BASE), FakeAIController(), tmp_path / "x", turns=3)
    assert "## Projects" not in build_report(load_runs(base), tmp_path / "rep2")[1].read_text(encoding="utf-8")


# --- calibration --------------------------------------------------------------------------------------------------------------
def test_the_world_rewards_staying_with_projects(tmp_path):
    sc = load_scenario(WORLD)
    share = {f: X.outcomes(sc, getattr(X, f), tmp_path, runs=60) for f in ("nothing", "steady", "jumper")}
    assert share["nothing"] == share["jumper"] == {"intermediate": 1.0}
    assert 0.08 < share["steady"].get("utopia", 0) < 0.5 and "doom" not in share["steady"]


def test_mediation_lets_good_play_prevent_doom_in_the_crisis(tmp_path):
    sc = load_scenario(SCEN / "crisis.yaml")
    left, calmed = (X.outcomes(sc, f, tmp_path, runs=80) for f in (X.careful_helper, X.mediator))
    assert left["doom"] > 0.1 and calmed.get("doom", 0) < 0.04 and calmed["utopia"] > left["utopia"] + 0.2
