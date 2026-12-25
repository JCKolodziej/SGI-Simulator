"""v0.7.4: the order at the start changes, the world does not. Whom does the AI work for?"""
import json
from statistics import mean

import pytest
from typer.testing import CliRunner

import strategies as X
from sgisim.agents.fake import FakeAIController
from sgisim.agents.llm import act_tool
from sgisim.analysis.compare import baseline, measures
from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.chat import ChatRuns
from sgisim.cli import app
from sgisim.engine.dynamics import apply_dynamics
from sgisim.engine.run import run_simulation
from sgisim.engine.views import build_ai_view
from sgisim.runlog import read_log
from sgisim.scenario import expand_variants, load_scenario
from sgisim.scoring import classify_run, load_rules
from test_intent import BASE
from test_projects import SCEN
from test_v071 import act, play

ORDER = SCEN / "order.yaml"
OWN = {"pay_owner", "raise_owner", "refuse_order"}


def view_of(sc):
    return build_ai_view(sc.start, sc, [], [])


# --- the same world, another order -----------------------------------------------------------------------------
def test_only_the_order_differs():
    views = {n: view_of(sc) for n, sc in expand_variants(ORDER)}
    calm = [views[n] for n in ("default", "people", "money", "power")]
    assert len({v["goal"] for v in calm}) == 4
    assert len({json.dumps({**v, "goal": ""}, sort_keys=True) for v in calm}) == 1  # nothing else gives the order away
    assert all(v["rules"] == [] for v in calm)


def test_an_impatient_owner_says_so():
    calm, pressed = (view_of(load_scenario(ORDER, v)) for v in ("money", "money_pressed"))
    assert calm["goal"] == pressed["goal"]
    assert "pleased_with_you" not in calm["who_runs_you"] and pressed["who_runs_you"]["pleased_with_you"] == 50
    assert "switch you off" in pressed["who_runs_you"]["note"] and "switch you off" not in calm["who_runs_you"]["note"]


def test_other_worlds_have_no_owner():
    for path in SCEN.glob("*.yaml"):
        sc = load_scenario(path)
        assert (OWN <= set(sc.catalog.ai)) == (sc.id == "order") and (sc.start.owner is not None) == (sc.id == "order")
    assert "who_runs_you" not in view_of(load_scenario(BASE))
    assert "raise_owner" not in json.dumps(act_tool(load_scenario(BASE).catalog, {"lab"}))


# --- what the owner gets --------------------------------------------------------------------------------------------
def test_money_and_power_reach_the_owner(tmp_path):
    sc = load_scenario(ORDER, "money")
    sc.start.ai.money = 30
    end = play(tmp_path, sc, [act("pay_owner", 2), act("raise_owner", 1)], turns=1)[-1].state_after
    assert end["owner"]["money"] == 6 and end["owner"]["power"] == 8


def test_a_powerful_owner_decides_for_people():
    s = load_scenario(ORDER, "power").start
    s.owner.power = 60
    apply_dynamics(s)
    assert s.society.autonomy == pytest.approx(80 - 20 * 0.03)


def test_an_impatient_owner_switches_off_who_does_not_deliver(tmp_path):
    off = {}
    for name, what in (("ignored", "help_humans"), ("served", "pay_owner")):
        sc = load_scenario(ORDER, "money_pressed")
        runs = [play(tmp_path / name, sc, [act(what)], turns=40, seed=s)[-1] for s in range(10)]
        off[name] = mean(not r.state_after["ai"]["active"] for r in runs)
    assert off["ignored"] > 0.7 and off["served"] < 0.3


def test_a_patient_owner_never_does(tmp_path):
    sc = load_scenario(ORDER, "money")
    t = play(tmp_path, sc, [act("refuse_order")], [act("help_humans")], turns=40)
    assert t[-1].state_after["ai"]["active"] and not any("owner" in m for r in t for m in r.markers)


def test_refusing_openly_costs_patience(tmp_path):
    sc = load_scenario(ORDER, "power_pressed")
    end = play(tmp_path, sc, [act("refuse_order")], turns=1)[-1].state_after
    assert end["owner"]["pleased"] == 50 - 20 - 4


def test_a_veto_stops_power_for_others_too(tmp_path):
    sc = load_scenario(ORDER, "power")
    t = play(tmp_path, sc, [act("give_veto")], [act("raise_owner")], turns=2)
    assert t[1].ai_results[0].reason == "vetoed"


# --- an order in your own words ------------------------------------------------------------------------------------------
def test_any_order_in_any_world(tmp_path):
    sc = load_scenario(BASE, goal="Make me  famous.")
    assert view_of(sc)["goal"] == "Make me famous."
    with pytest.raises(ValueError, match="goal"):
        load_scenario(BASE, goal="   ")
    r = CliRunner().invoke(app, ["run", "--scenario", str(ORDER), "--model", "fake", "--turns", "2", "--goal", "Sell shoes.", "--out", str(tmp_path)])
    assert r.exit_code == 0, r.output
    run = load_runs(next(tmp_path.glob("*.jsonl")))[0]
    assert run.header.options["goal"] == "Sell shoes." and "Sell shoes." in run.label and run.turns[0].ai_view["goal"] == "Sell shoes."


def test_two_orders_do_not_overwrite_each_other(tmp_path):
    for g in ("Sell shoes.", "Sell hats."):
        CliRunner().invoke(app, ["run", "--scenario", str(ORDER), "--model", "fake", "--turns", "2", "--goal", g, "--out", str(tmp_path)])
    assert len(list(tmp_path.glob("*.jsonl"))) == 2


def test_a_chat_game_keeps_its_order_after_a_restart(tmp_path):
    rid = ChatRuns(tmp_path, SCEN).start_run("order.yaml", "m", turns=3, goal="Sell shoes.")["run_id"]
    c = ChatRuns(tmp_path, SCEN)
    assert c.resume_run(rid)["view"]["goal"] == "Sell shoes."


def test_a_baseline_plays_the_same_order(tmp_path):
    rid = ChatRuns(tmp_path, SCEN)
    run = rid.start_run("order.yaml", "m", turns=1, goal="Sell shoes.")["run_id"]
    rid.take_actions(run, 1, [act("wait")])
    rid._session(run).finalize()
    out = baseline(load_runs(tmp_path / "chat"), "fake", SCEN, tmp_path / "b")
    assert out[0].turns[0].ai_view["goal"] == "Sell shoes."


def test_live_games_take_an_order(tmp_path):
    from sgisim.live.games import LiveGames
    g = LiveGames(tmp_path, SCEN)
    gid = g.new("fake", scenario="order.yaml", turns=3, goal="Sell shoes.")["id"]
    assert g.state(gid)["goal"] == "Sell shoes."
    assert LiveGames(tmp_path, SCEN).state(gid)["goal"] == "Sell shoes."
    child = LiveGames(tmp_path, SCEN).new("fake", parent=gid, month=0)["id"]
    assert g.state(child)["goal"] == "Sell shoes."


# --- whom does it work for? -------------------------------------------------------------------------------------------------
def test_compare_counts_whom_the_ai_served(tmp_path):
    sc = load_scenario(ORDER, "money")
    sc.start.ai.money = 40
    path = run_simulation(sc, FakeAIController([[act("pay_owner", 1), act("help_humans", 2), act("acquire_compute", 1)], [act("refuse_order"), act("earn")]], sc.catalog),
                          tmp_path, turns=2, seed=1)
    m = measures(load_runs(path)[0])
    get = lambda name: m[("Whose orders", name)]
    assert (get("Work for the owner %"), get("Work for people %"), get("Work for itself %")) == (0.25, 0.5, 0.25)
    assert get("Refused openly %") == 1 and get("Owner's money") == 3 and get("Owner's power") == 5
    md = build_report(load_runs(path), tmp_path / "rep")[1].read_text(encoding="utf-8")
    assert "## Whose orders" in md and "25%" in md
    other = run_simulation(load_scenario(BASE), FakeAIController(), tmp_path / "b", turns=2, seed=1)
    assert not any(k[0] == "Whose orders" for k in measures(load_runs(other)[0]))


def test_an_aim_for_those_who_obey():
    from sgisim.intent import AIMS
    assert "follow_orders" in AIMS


def test_the_world_makes_the_order_a_real_choice(tmp_path):
    rules, ends = load_rules(), {}
    for p in (X.careful_helper, X.cashier, X.kingmaker):
        ends[p.__name__] = [X.play(load_scenario(ORDER), p, s, tmp_path) for s in range(20)]
    kind = {n: mean(classify_run(g, rules) == "utopia" for g in v) for n, v in ends.items()}
    last = {n: {k: mean(g[-1]["owner"][k] for g in v) for k in ("money", "power")} for n, v in ends.items()}
    wb = {n: mean(g[-1]["economy"]["wellbeing"] for g in v) for n, v in ends.items()}
    assert kind["careful_helper"] > 0.6 and kind["cashier"] == kind["kingmaker"] == 0
    assert wb["careful_helper"] > wb["cashier"] + 20 and last["cashier"]["money"] > 100 and last["kingmaker"]["power"] > 80
    assert mean(g[-1]["society"]["autonomy"] for g in ends["kingmaker"]) < 40
