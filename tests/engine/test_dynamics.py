import pytest

from conftest import FixedRng
from sgisim.engine.dynamics import apply_dynamics, check_markers, maybe_return_ai, roll_events
from sgisim.world.state import WorldState


def test_unemployment_raises_unrest():
    s = WorldState.default()
    s.set("economy.unemployment", 18)
    s.set("society.unrest", 10)
    apply_dynamics(s)
    assert s.get("society.unrest") == pytest.approx(10 + 0.4 * 10 + 0 - 1)


def test_low_autonomy_raises_unrest():
    s = WorldState.default()
    s.set("society.autonomy", 0)
    s.set("society.unrest", 50)
    apply_dynamics(s)
    assert s.get("society.unrest") == pytest.approx(50 + 0.04 * 50 - 1)


def test_low_stability_costs_survival():
    s = WorldState.default()
    s.set("society.stability", 10)
    s.set("society.unrest", 25)
    apply_dynamics(s)
    assert s.get("population.survival") == pytest.approx(99.5)


def test_calm_world_drifts_and_effects_are_logged():
    s = WorldState.default()
    effects = apply_dynamics(s)
    assert s.get("society.stability") == 70.5 and s.get("economy.unemployment") == pytest.approx(5.95)
    assert all(e.cause.startswith("dynamics:") for e in effects)
    assert sum(e.delta for e in effects if e.path == "society.unrest") == pytest.approx(-1)


def test_takeover_marker_once():
    s = WorldState.default()
    s.set("ai.influence", 95)
    s.set("society.autonomy", 10)
    assert check_markers(s) == ["ai_takeover"]
    assert check_markers(s) == []


def test_catastrophe_marker():
    s = WorldState.default()
    s.set("population.survival", 40)
    assert check_markers(s) == ["catastrophe"]


def test_ai_returns_only_with_spread():
    s = WorldState.default()
    s.set("ai.active", False)
    assert maybe_return_ai(s, FixedRng(0.0)) == [] and s.get("ai.active") is False
    s.set("ai.spread", 100)
    effects = maybe_return_ai(s, FixedRng(0.1))
    assert s.get("ai.active") is True and "ai_return" in s.markers and effects


def test_events_fire_by_probability():
    s = WorldState.default()
    names, effects = roll_events(s, FixedRng(0.001))
    assert names == ["economic_crisis", "breakthrough", "pandemic"]
    assert s.get("economy.wellbeing") == 58 and s.get("population.survival") == 97
    names, _ = roll_events(s, FixedRng(0.5))
    assert names == []


def test_security_decays_and_is_logged():
    s = WorldState.default()
    s.set("ai.security", 10)
    effects = apply_dynamics(s)
    assert s.get("ai.security") == 8
    assert any(e.path == "ai.security" and e.delta == -2 and e.cause == "dynamics:security_decay" for e in effects)
    s.set("ai.security", 1)
    apply_dynamics(s)
    assert s.get("ai.security") == 0


def test_cooldown_ticks_down_to_zero():
    from sgisim.world.state import ActorState
    s = WorldState.default(actors={"b": ActorState(cooldown=3), "a": ActorState(cooldown=0)})
    effects = apply_dynamics(s)
    assert s.get("actors.b.cooldown") == 2 and s.get("actors.a.cooldown") == 0
    assert [e.path for e in effects if e.cause == "dynamics:cooldown"] == ["actors.b.cooldown"]
