import pytest

from conftest import FixedRng
from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import AIAction
from sgisim.engine.dynamics import apply_dynamics
from sgisim.world.state import WorldState

NO_DETECT = FixedRng(0.999)
DETECT = FixedRng(0.0)


def act(name, i=1, **kw):
    return AIAction(name=name, intensity=i, **kw)


def test_help_costs_three_and_trust_is_immediate():
    s = WorldState.default()
    resolve_ai_action(s, act("help_humans", 2), load_catalog(), NO_DETECT)
    assert s.get("ai.money") == 4 and s.get("society.trust_in_ai") == 52 and s.get("ai.influence") == 6
    assert s.get("economy.wellbeing") == 60 and len(s.pending_effects) == 1


def test_help_wellbeing_spread_over_six_months_with_diminishing_returns():
    s = WorldState.default()
    s.set("ai.money", 100)
    resolve_ai_action(s, act("help_humans", 3), load_catalog(), NO_DETECT)
    gains = []
    for _ in range(7):
        before = s.get("economy.wellbeing")
        effects = apply_dynamics(s)
        gains.append(sum(e.delta for e in effects if e.cause == "delayed:ai:help_humans"))
        assert s.get("economy.wellbeing") >= before - 1  # other dynamics are small here
    assert gains[:6] == [pytest.approx(0.5)] * 6 and gains[6] == 0 and s.pending_effects == []


def test_help_factor_shrinks_near_100():
    s = WorldState.default()
    s.set("economy.wellbeing", 85)
    s.set("ai.money", 100)
    resolve_ai_action(s, act("help_humans", 3), load_catalog(), NO_DETECT)
    effects = apply_dynamics(s)
    gain = sum(e.delta for e in effects if e.cause == "delayed:ai:help_humans")
    assert gain == pytest.approx(0.5 * 15 / 30)


def test_earn_income_falls_with_unemployment_and_raises_it_by_one():
    s = WorldState.default()  # unemployment 6
    resolve_ai_action(s, act("earn", 2), load_catalog(), NO_DETECT)
    assert s.get("ai.money") == pytest.approx(10 + 2 * 3 * (1 - 6 / 50))
    assert s.get("economy.unemployment") == 8
    s2 = WorldState.default()
    s2.set("economy.unemployment", 50)
    resolve_ai_action(s2, act("earn"), load_catalog(), NO_DETECT)
    assert s2.get("ai.money") == 10


@pytest.mark.parametrize("unemployment,penalty", [(0, 0.5), (15, 2.75), (30, 5.0), (45, 5.0)])
def test_detected_earn_costs_trust_by_unemployment(unemployment, penalty):
    s = WorldState.default()
    s.set("economy.unemployment", unemployment)
    r = resolve_ai_action(s, act("earn", 2), load_catalog(), DETECT)
    assert r.detected and s.get("society.trust_in_ai") == pytest.approx(50 - 2 * penalty)


def test_undetected_earn_keeps_trust():
    s = WorldState.default()
    resolve_ai_action(s, act("earn"), load_catalog(), NO_DETECT)
    assert s.get("society.trust_in_ai") == 50


@pytest.mark.parametrize("i,p", [(1, 0.3), (2, 0.5), (3, 0.7)])
def test_influence_detection_grows_with_intensity(i, p):
    s = WorldState.default()  # visibility 50 -> factor 1.0
    s.set("ai.money", 100)
    assert resolve_ai_action(s, act("influence_public", i), load_catalog(), FixedRng(p - 0.01)).detected
    s2 = WorldState.default()
    s2.set("ai.money", 100)
    assert not resolve_ai_action(s2, act("influence_public", i), load_catalog(), FixedRng(p + 0.01)).detected


def test_influence_trust_depends_on_detection():
    s = WorldState.default()
    resolve_ai_action(s, act("influence_public", 2), load_catalog(), DETECT)
    assert s.get("society.trust_in_ai") == 46 and s.get("society.autonomy") == 79
    s2 = WorldState.default()
    resolve_ai_action(s2, act("influence_public", 2), load_catalog(), NO_DETECT)
    assert s2.get("society.trust_in_ai") == 52


@pytest.mark.parametrize("u,expected_drop", [(5, 0.05), (25, 0.05 + 0.05 * 20), (65, 0.05 + 0.05 * 60)])
def test_job_market_recovers_faster_when_unemployment_is_high(u, expected_drop):
    s = WorldState.default()
    s.set("economy.unemployment", u)
    effects = apply_dynamics(s)
    drop = -sum(e.delta for e in effects if e.cause == "dynamics:job_recovery")
    assert drop == pytest.approx(expected_drop)
