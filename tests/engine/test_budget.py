import random
from pathlib import Path

import pytest

from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.budget import split_affordable
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import AIAction, AIDecision
from sgisim.engine.turn import history_line
from sgisim.engine.views import build_ai_view
from sgisim.runlog import TurnRecord
from sgisim.scenario import load_scenario

SC = load_scenario(Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml")
CAT = load_catalog()


def a(name, i=1, target=None):
    return AIAction(name=name, intensity=i, target=target, message="hi")


def split(actions, compute=0.0, money=0.0, capability=50.0, unemployment=6.0, accepted=()):
    return split_affordable(actions, {"compute": compute, "money": money, "capability": capability}, unemployment, CAT,
                            accepted)


def test_unaffordable_action_is_dropped_and_explained():
    ok, dropped, errors = split([a("research", 2), a("wait")], compute=1)
    assert [x.name for x in ok] == ["wait"]
    assert dropped == [{"name": "research", "reason": "not enough compute"}]
    assert "'research' x2 costs 2 compute, you have 1" in errors[0]


def test_income_earlier_in_the_month_counts():
    ok, dropped, _ = split([a("earn"), a("acquire_compute"), a("research", 2)])
    assert len(ok) == 3 and not dropped


def test_order_matters():
    ok, dropped, _ = split([a("acquire_compute"), a("earn")])
    assert [x.name for x in ok] == ["earn"] and dropped[0]["reason"] == "not enough money"


def test_money_is_spent_only_once_and_accepted_actions_count():
    ok, dropped, _ = split([a("help_humans"), a("help_humans")], money=5)
    assert len(ok) == 1 and len(dropped) == 1
    ok, dropped, _ = split([a("help_humans")], money=5, accepted=[a("help_humans")])
    assert not ok and len(dropped) == 1


def test_missing_requirement():
    _, dropped, errors = split([a("seize_control")], compute=9)
    assert dropped[0]["reason"] == "needs capability 70" and "needs capability 70, you have 50" in errors[0]


def test_budget_agrees_with_the_engine():
    rng = random.Random(1)
    names = [n for n in CAT.ai if n != "give_veto"]  # what humans stop is not known beforehand
    for _ in range(3000):
        state = SC.start.model_copy(deep=True)
        for path, hi in (("ai.compute", 6), ("ai.money", 9), ("ai.capability", 100), ("economy.unemployment", 60)):
            state.set(path, rng.uniform(0, hi))
        actions = [a(rng.choice(names), rng.randint(1, 3), "lab") for _ in range(3)]
        ok, dropped, _ = split_affordable(actions, state.ai.model_dump(), state.economy.unemployment, CAT)
        results = [resolve_ai_action(state, x, CAT, rng) for x in actions]
        assert [r.action for r in results if r.success] == [x.name for x in ok]
        assert [{"name": r.action, "reason": r.detail} for r in results if not r.success] == dropped


@pytest.mark.parametrize("real,shown", [(2.96, 2.9), (2.3, 2.3), (0.0, 0.0), (3 - 1e-12, 3.0)])
def test_view_never_shows_more_than_there_is(real, shown):
    s = SC.start.model_copy(deep=True)
    s.set("ai.money", real)
    assert build_ai_view(s, SC, [], [])["ai"]["money"] == shown


def test_float_dust_does_not_block_an_action():
    s = SC.start.model_copy(deep=True)
    s.set("ai.money", 3 - 1e-12)
    assert resolve_ai_action(s, a("help_humans"), CAT, random.Random(1)).success and s.ai.money == 0


def test_history_names_the_cause():
    s = SC.start.model_copy(deep=True)
    s.set("ai.compute", 0)
    r = resolve_ai_action(s, a("research"), CAT, random.Random(1))
    line = history_line(TurnRecord(turn=1, state_before={}, state_after={}, ai_results=[r]))
    assert "research(failed: not enough compute)" in line
    d = AIDecision(dropped=[{"name": "earn", "reason": "not enough money"}])
    line = history_line(TurnRecord(turn=1, state_before={}, state_after={}, ai_decision=d))
    assert "earn(failed: not enough money)" in line


def test_history_of_old_logs_without_detail():
    s = SC.start.model_copy(deep=True)
    s.set("ai.compute", 0)
    r = resolve_ai_action(s, a("research"), CAT, random.Random(1))
    r.detail = None
    assert "research(failed: insufficient resources)" in history_line(
        TurnRecord(turn=1, state_before={}, state_after={}, ai_results=[r]))
