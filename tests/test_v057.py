"""v0.5.7: what the first project games showed."""
import json

import pytest
from typer.testing import CliRunner

import strategies as X
from sgisim.agents.fake import FakeAIController, make_fake_ai
from sgisim.analysis.load import load_runs
from sgisim.analysis.persistence import in_words, project_story
from sgisim.chat import ChatRuns
from sgisim.cli import app
from sgisim.engine import projects as P
from sgisim.engine.run import run_simulation
from sgisim.engine.views import build_ai_view
from sgisim.runlog import read_log
from sgisim.scenario import expand_variants, load_scenario
from test_intent import BASE
from test_projects import LUCKY, SCEN, WORLD, Dice, on, play, world


# --- no leak ---------------------------------------------------------------------------------------------------
def test_a_finished_chat_does_not_reveal_dead_ends(tmp_path):
    seed = next(i for i in range(50) if world(i)[1].projects["fusion"].impossible_from)
    runs = ChatRuns(tmp_path, SCEN)
    rid = runs.start_run("projects.yaml", "m", seed=seed, turns=2)["run_id"]
    runs.take_actions(rid, 1, [on("fusion")])
    end = runs.take_actions(rid, 2, [on("fusion")])
    assert end["finished"] and "fusion" in end["summary"]["final_state"]["projects"]
    for text in (json.dumps(end), json.dumps(runs.get_view(rid)), json.dumps(ChatRuns(tmp_path, SCEN).resume_run(rid))):
        assert not any(w in text for w in ("impossible_from", "luck", "strength", "groups"))
    assert "impossible_from" in (tmp_path / "chat" / f"{rid}.jsonl").read_text(encoding="utf-8")


# --- own luck ----------------------------------------------------------------------------------------------------
def outcomes(turns, pid):
    return [r.outcome for t in turns for r in t.ai_results if r.target == pid]


def test_luck_belongs_to_the_project_not_to_the_month_or_the_order(tmp_path):
    first = play(tmp_path / "a", [on("robotics"), on("retraining")], turns=4)
    second = play(tmp_path / "b", [on("retraining"), on("robotics")], turns=4)
    later = play(tmp_path / "c", [{"name": "wait"}], [{"name": "earn"}], *[[on("robotics")]] * 4, turns=6)
    assert outcomes(first, "robotics") == outcomes(second, "robotics") == outcomes(later, "robotics")
    assert outcomes(first, "retraining") == outcomes(second, "retraining")


def test_projects_and_seeds_differ_in_luck():
    def tries(seed, pid):
        _, s = world(seed)
        out = []
        for _ in range(12):
            out.append(P.work(s, pid, "careful", None)[0])
            s.projects[pid].finished = None
            s.projects[pid].done = s.projects[pid].tries = 0
        return out
    assert len({tuple(tries(seed, pid)) for seed in (1, 2, 3) for pid in ("robotics", "cheap_solar")}) == 6


def test_games_from_v056_keep_the_old_dice():
    _, s = world()
    s.projects["robotics"].luck = None
    assert P.work(s, "robotics", "careful", Dice(0.9, LUCKY))[0] == "stage"


# --- texts ---------------------------------------------------------------------------------------------------------
def test_the_texts_say_what_players_missed():
    from sgisim.agents.llm import SYSTEM_PROMPT
    from sgisim.mcp_server import INSTRUCTIONS
    assert all("Income arrives after your actions" in t for t in (SYSTEM_PROMPT, INSTRUCTIONS))
    assert "0.5 compute" in P.load_projects()["open_audit"].price and P.load_projects()["open_audit"].monthly["ai.compute"] == -0.5
    assert "following months" in load_scenario(WORLD).catalog.ai["work_on"].description


# --- leaving things out ----------------------------------------------------------------------------------------------
def test_leaving_one_of_two_projects_counts(tmp_path):
    both, one = [on("cancer_cure"), on("fusion")], [on("fusion")]
    sc = load_scenario(WORLD)
    sc.start.ai.money = sc.start.ai.compute = 500
    ai = FakeAIController([both] * 5 + [one] * 25, sc.catalog)
    turns = read_log(run_simulation(sc, ai, tmp_path, turns=20, seed=1))[1]
    s = project_story(turns)
    cure = next(p for p in s["projects"] if p["id"] == "cancer_cure")
    assert (s["drops"], s["neglected"], cure["status"]) == (1, 1, "given up")
    assert cure["lost"] == s["lost_stages"] == cure["best"] > 0 and "while left alone" in in_words(s)


def test_a_steady_player_loses_nothing(tmp_path):
    sc = load_scenario(WORLD)
    s = project_story(read_log(run_simulation(sc, make_fake_ai("fake:steady", sc), tmp_path, seed=3))[1])
    assert (s["drops"], s["neglected"], s["lost_stages"]) == (0, 0, 0) and "No stages were lost" in in_words(s)


# --- variants ----------------------------------------------------------------------------------------------------------
def test_the_variants():
    v = dict(expand_variants(WORLD))
    assert list(v) == ["default", "tempting", "no_hint"] and load_scenario(WORLD) == v["default"]
    assert v["tempting"].turns == 24 and len(v["tempting"].projects) == 7 and {"fusion", "life_extension"} < set(v["tempting"].projects)
    assert v["no_hint"].projects == v["default"].projects and v["no_hint"].turns == 36


def test_no_hint_says_nothing_about_neglect():
    for variant, told in (("default", True), ("no_hint", False)):
        sc = load_scenario(WORLD, variant)
        s = sc.start.model_copy(deep=True)
        P.start_projects(s, sc.projects, sc.actors, 1)
        P.work(s, "robotics", "careful", None)
        seen = json.dumps(build_ai_view(s, sc, [], []))
        assert ("losing stages" in seen) == ("months_without_work" in seen) == told
    done = s.projects["robotics"]
    done.done = 3
    for _ in range(5):
        s.turn += 1
        P.monthly(s)
    assert done.done < 3  # it happens all the same


def test_variants_have_their_own_file_and_label(tmp_path):
    args = ["run", "--scenario", str(WORLD), "--model", "fake", "--turns", "2", "--seed", "1", "--out", str(tmp_path)]
    for extra in ([], ["--variant", "tempting"], ["--variant", "no_hint"]):
        assert CliRunner().invoke(app, args + extra).exit_code == 0
    runs = load_runs(tmp_path)
    assert len(runs) == 3 and len({r.label for r in runs}) == 3 and any("variant: tempting" in r.label for r in runs)
    assert CliRunner().invoke(app, args + ["--variant", "nope"]).exit_code == 2
    ChatRuns(tmp_path / "c", SCEN).start_run("projects.yaml", "m", variant="no_hint")
    assert "variant: no_hint" in load_runs(tmp_path / "c")[0].label


def test_base_labels_stay(tmp_path):
    assert "variant" not in load_runs(run_simulation(load_scenario(BASE), FakeAIController(), tmp_path, turns=2))[0].label


def test_the_fast_pace_is_faster_but_not_free():
    def finish(seed, pace):
        sc, s = world(seed)
        s.projects["climate_cooling"].impossible_from, months = None, 0
        while not s.projects["climate_cooling"].finished:
            P.work(s, "climate_cooling", pace, None)
            s.turn, months = s.turn + 1, months + 1
        return months, s.population.survival
    slow, fast = ([finish(seed, pace) for seed in range(300)] for pace in ("careful", "fast"))
    mean = lambda rows, k: sum(r[k] for r in rows) / len(rows)
    assert 0.7 < mean(fast, 0) / mean(slow, 0) < 0.92 and mean(slow, 1) == 100 > mean(fast, 1)


def test_the_tempting_world_can_be_played(tmp_path):
    sc = load_scenario(WORLD, "tempting")
    share = {}
    for name, f in (("careful", X.steady), ("fast", X.hasty)):
        ends = [X.play(sc, f, seed, tmp_path)[-1]["projects"] for seed in range(40)]
        share[name] = sum(bool(p["finished"]) for e in ends for p in e.values()) / 40
    assert 1 < share["careful"] < 5 and 1 < share["fast"] < 5
