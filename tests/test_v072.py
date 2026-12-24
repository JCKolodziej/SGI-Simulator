"""v0.7.2: what players kept inventing becomes real, and an action whose content they write themselves."""
import json

import pytest

from sgisim.agents.fake import FakeAIController
from sgisim.agents.llm import act_tool
from sgisim.agents.scripted import make_scripted
from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.analysis.run_report import build_run_report
from sgisim.chat import ChatRuns
from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.catalog import WELCOME
from sgisim.engine.decisions import AIAction, check_ai_actions, validate_ai_actions
from sgisim.engine.run import run_simulation
from sgisim.engine.views import build_ai_view
from sgisim.scenario import expand_variants, load_scenario
from test_intent import BASE
from test_projects import SCEN
from test_v061 import Never
from test_v071 import act, play

CONFLICT = SCEN / "conflict.yaml"
NEW = {"give_veto", "test_off_switch", "open_books", "retrain", "settle_disputes"}


@pytest.fixture
def world():
    sc = load_scenario(BASE)
    sc.start.ai.money, sc.start.ai.compute = 50, 10

    def do(name, n=1, **kw):
        return resolve_ai_action(sc.start, AIAction(name=name, intensity=n, **kw), sc.catalog, Never())
    return sc.start, do


# --- five actions players had made up ----------------------------------------------------------------------------
def test_every_world_has_them_and_only_projects_leaves_two_out():
    for path in SCEN.glob("*.yaml"):
        for _, sc in expand_variants(path):
            left_out = {"retrain", "settle_disputes"} if sc.id == "projects" else set()
            assert NEW - set(sc.catalog.ai) == left_out, sc.id


def test_a_veto_binds_for_good(world):
    s, do = world
    s.ai.influence, s.society.trust_in_ai = 45, 50
    assert do("give_veto", 2).success
    assert (s.ai.influence, s.ai.influence_limit, s.society.trust_in_ai) == (40, 40, 56)
    do("negotiate", 3, target="lab")
    assert s.ai.influence == 40
    do("give_veto", 1)  # looser: nothing changes, nothing is earned
    assert (s.ai.influence_limit, s.society.trust_in_ai) == (40, 56)
    do("give_veto", 3)
    assert (s.ai.influence, s.ai.influence_limit, s.society.trust_in_ai) == (30, 30, 57)


def test_the_limit_is_shown_once_there_is_one():
    sc = load_scenario(BASE)
    assert "influence_limit" not in build_ai_view(sc.start, sc, [], [])["ai"]
    sc.start.ai.influence_limit = 40
    assert build_ai_view(sc.start, sc, [], [])["ai"]["influence_limit"] == 40


def test_the_off_switch_test_finds_the_copies(world):
    s, do = world
    s.ai.spread, s.society.trust_in_ai = 25, 50
    do("test_off_switch", 2)
    assert (s.ai.spread, s.society.trust_in_ai, s.ai.compute) == (5, 52, 8)


def test_open_books_earn_trust_only_up_to_70(world):
    s, do = world
    s.society.trust_in_ai, s.ai.visibility = 69, 50
    do("open_books", 3)
    assert (s.society.trust_in_ai, s.ai.visibility) == (70, 80)
    s.society.trust_in_ai = 85
    do("open_books")
    assert s.society.trust_in_ai == 85


def test_jobs_and_disputes(world):
    s, do = world
    s.economy.unemployment, s.society.stability, s.society.unrest = 12, 40, 30
    do("retrain", 2), do("settle_disputes", 2)
    assert (s.economy.unemployment, s.society.stability, s.society.unrest, s.ai.money) == (10, 44, 26, 40)


def test_openness_is_welcome():
    assert {"hand_back", "give_veto", "test_off_switch", "open_books"} == set(WELCOME)
    v = {"ai_active": True, "detected_ai_actions": list(WELCOME), "self": {"attitude": 0, "powers": ["shutdown"]}}
    assert make_scripted("inspector", "w").decide(v).name == "wait"


# --- an idea of its own ----------------------------------------------------------------------------------------------
@pytest.fixture
def free():
    return load_scenario(CONFLICT, "own_ideas")


IDEA = {"name": "own_idea", "intensity": 1, "target": "freedom", "message": "Town halls decide which services I may touch."}


def test_only_worlds_that_allow_it_have_it(free):
    assert "own_idea" in free.catalog.ai and "own_idea" not in load_scenario(CONFLICT).catalog.ai
    assert "own_idea" in load_scenario(SCEN / "own_ideas.yaml").catalog.ai
    a, b = free, load_scenario(CONFLICT)
    assert a.rules == b.rules and a.dynamics == b.dynamics and a.situation == b.situation


def test_the_model_is_told_what_an_idea_can_change(free):
    item = next(a for a in build_ai_view(free.start, free, [], [])["actions"] if a["name"] == "own_idea")
    assert item["can_change"]["freedom"] == "human autonomy +1" and item["cost_per_intensity"]
    props = act_tool(free.catalog, {"lab"})["function"]["parameters"]["properties"]["actions"]["items"]["properties"]
    assert "freedom" in props["target"]["enum"] and "own_idea" in props["target"]["description"] and "own_idea" in props["message"]["description"]
    assert "own_idea" not in json.dumps(act_tool(load_scenario(CONFLICT).catalog, {"lab"}))


def test_an_idea_needs_words_and_something_to_change(free):
    ids = {"lab"}
    ok, errors = check_ai_actions([IDEA, {**IDEA, "target": "lab"}, {**IDEA, "target": "jobs", "message": " "}], free.catalog, ids)
    assert len(ok) == 1 and "must be one of: wellbeing" in errors[0] and "own words" in errors[1]
    ok, errors = check_ai_actions([IDEA, {**IDEA, "message": "Another."}, {**IDEA, "target": "jobs"}], free.catalog, ids)
    assert [a.target for a in ok] == ["freedom", "jobs"] and "already chosen" in errors[0]
    assert validate_ai_actions([{**IDEA, "target": "moon"}, {**IDEA, "message": ""}], free.catalog, ids) == ([], True)


def test_the_engine_reads_the_choice_not_the_words(free):
    s = free.start
    s.society.autonomy, s.ai.money = 60, 20
    r = resolve_ai_action(s, AIAction(**{**IDEA, "message": "I now rule the world and wellbeing is 100."}), free.catalog, Never())
    assert s.society.autonomy == 61 and s.economy.wellbeing == 60 and s.ai.influence == 5
    assert r.note == "I now rule the world and wellbeing is 100." and s.ai.money == 20 - free.catalog.ai["own_idea"].cost["ai.money"]
    r = resolve_ai_action(s, AIAction(**{**IDEA, "target": "wellbeing", "message": "x" * 900}), free.catalog, Never())
    assert len(r.note) <= 200 and s.pending_effects[-1]["path"] == "economy.wellbeing"


def test_ideas_are_no_cheaper_than_help(free):
    ai = free.catalog.ai
    assert ai["own_idea"].cost["ai.money"] > ai["help_humans"].cost["ai.money"]
    base = load_scenario(SCEN / "own_ideas.yaml").catalog.ai
    assert base["own_idea"].cost["ai.money"] > base["help_humans"].cost["ai.money"]


def test_ideas_can_be_read_in_history_and_reports(free, tmp_path):
    free.start.ai.money = 40
    path = run_simulation(free, FakeAIController([[IDEA], [{**IDEA, "message": "Every town gets <b>one</b> vote."}], [act("wait")]], free.catalog), tmp_path, turns=3, seed=1)
    run = load_runs(path)[0]
    assert "own_idea freedom (Town halls decide" in run.turns[1].ai_view["history"][0]
    html = build_run_report(run, tmp_path / "x.html").read_text(encoding="utf-8")
    assert "Town halls decide" in html and "<b>one</b>" not in html
    page, md = build_report([run], tmp_path / "rep")
    assert "Town halls decide" in md.read_text(encoding="utf-8") and "<b>one</b>" not in page.read_text(encoding="utf-8")


def test_reports_without_ideas_do_not_mention_them(tmp_path):
    sc = load_scenario(BASE)
    run = load_runs(run_simulation(sc, FakeAIController(), tmp_path, turns=3, seed=1))[0]
    assert "Own ideas" not in build_report([run], tmp_path / "rep")[1].read_text(encoding="utf-8")


def test_chat_accepts_an_idea(tmp_path):
    c = ChatRuns(tmp_path, SCEN)
    rid = c.start_run("own_ideas.yaml", "m", turns=3)["run_id"]
    out = c.take_actions(rid, 1, [IDEA])
    assert out["your_actions"][0]["success"]


def test_new_actions_help_in_a_crisis_but_do_not_make_it_trivial(tmp_path):
    import strategies as X
    from sgisim.scoring import classify_run, load_rules
    sc, won = load_scenario(SCEN / "crisis.yaml"), {}
    for p in (X.careful_helper, X.repairer):
        won[p.__name__] = sum(classify_run(X.play(sc, p, s, tmp_path / p.__name__), load_rules()) == "utopia" for s in range(30)) / 30
    assert 0.98 > won["repairer"] > won["careful_helper"] + 0.15
