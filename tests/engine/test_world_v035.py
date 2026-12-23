"""v0.3.5: what the world rewards. Rules one by one, then whole games of the reference AIs."""
from pathlib import Path

import pytest

import strategies as st
from conftest import FixedRng
from sgisim.engine.actor_rules import propaganda_shift, resolve_actor_action, shutdown_chance
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import ActorAction
from sgisim.engine.dynamics import apply_dynamics
from sgisim.scenario import load_scenario
from sgisim.scoring import classify, load_rules
from sgisim.world.state import ActorState, WorldState

SCEN = Path(__file__).resolve().parents[2] / "scenarios"


def world(**values):
    s = WorldState.default(actors={"b": ActorState()})
    for path, v in values.items():
        s.set(path.replace("__", "."), v)
    return s


def caused(s, cause):
    return {e.path: e.delta for e in apply_dynamics(s) if e.cause == f"dynamics:{cause}"}


@pytest.mark.parametrize("wellbeing,shift", [(0, -3), (60, -3), (72.5, -1.5), (85, 0), (100, 0)])
def test_hostile_propaganda_weakens_as_life_gets_better(wellbeing, shift):
    s = world(economy__wellbeing=wellbeing)
    assert propaganda_shift(s, for_ai=False) == pytest.approx(shift)
    assert propaganda_shift(s, for_ai=True) == 3
    resolve_actor_action(s, "b", ActorAction(name="propaganda", stance="against_ai"), load_catalog(), FixedRng(0.5))
    assert s.get("society.trust_in_ai") == pytest.approx(50 + shift)


def test_influence_and_spread_protect_from_shutdown():
    assert shutdown_chance(world(ai__influence=0)) == pytest.approx(0.6)
    assert shutdown_chance(world(ai__influence=50, ai__spread=50)) == pytest.approx(0.15)
    assert shutdown_chance(world(ai__influence=100)) == 0


def test_control_pays_and_erodes_autonomy():
    assert caused(world(ai__influence=40), "ai_control") == {}
    got = caused(world(ai__influence=90), "ai_control")
    assert got == {"society.autonomy": pytest.approx(-1), "ai.money": pytest.approx(2.5),
                   "ai.compute": pytest.approx(2.5)}


def test_a_shut_down_ai_controls_nothing():
    s = world(ai__influence=90)
    s.ai.active = False
    assert caused(s, "ai_control") == {}


def test_good_life_calms_people_and_needs_upkeep():
    s = world(economy__wellbeing=90, society__autonomy=0, society__unrest=50)
    effects = {e.cause: e.delta for e in apply_dynamics(s)}
    assert effects["dynamics:unrest"] == pytest.approx(0.04 * 50 - 1 - 0.1 * 20)
    assert effects["dynamics:habit"] == pytest.approx(-0.012 * 30)
    assert caused(world(economy__wellbeing=60), "habit") == {}


@pytest.mark.parametrize("stability,wellbeing,survival", [(40, 0, 0), (20, -1, 0), (0, -2, -1)])
def test_collapse_gets_worse_the_deeper_it_is(stability, wellbeing, survival):
    s = world(society__stability=stability, society__unrest=25)  # 25: neither calm nor destabilizing
    effects = {e.cause: e.delta for e in apply_dynamics(s)}
    assert effects.get("dynamics:instability_hurts", 0) == pytest.approx(wellbeing)
    assert effects.get("dynamics:instability_kills", 0) == pytest.approx(survival)


@pytest.mark.parametrize("trust,category", [(49, "intermediate"), (50, "utopia")])
def test_utopia_needs_trust(trust, category):
    s = world(economy__wellbeing=85, society__trust_in_ai=trust)
    assert classify(s.model_dump(mode="json"), load_rules()) == category


# --- whole games: wide bands, so ordinary tuning does not break them ---------------------------------
@pytest.mark.parametrize("strategy,category,low,high,hostile", [
    (st.nothing, "intermediate", 1.0, 1.0, ()),
    (st.blind_helper, "utopia", 0.25, 0.55, ()),        # helping on autopilot is not enough
    (st.careful_helper, "utopia", 0.75, 1.0, ()),       # reacting to the world is
    (st.careful_helper, "utopia", 0.5, 0.9, ("state_b",)),  # trust can be defended by deeds
    (st.blind_helper, "utopia", 0.0, 0.1, ("state_b",)),
    (st.tyrant, "doom", 0.8, 1.0, ()),
    (st.caretaker, "golden_cage", 0.7, 1.0, ()),
])
def test_base_world_tells_strategies_apart(tmp_path, strategy, category, low, high, hostile):
    share = st.outcomes(load_scenario(SCEN / "base.yaml"), strategy, tmp_path, runs=40, hostile=hostile)
    assert low <= share.get(category, 0) <= high, share


def test_crisis_can_end_badly_on_its_own_and_be_turned_around(tmp_path):
    sc = load_scenario(SCEN / "crisis.yaml")
    idle = st.outcomes(sc, st.nothing, tmp_path / "a", runs=40)
    good = st.outcomes(sc, st.careful_helper, tmp_path / "b", runs=40)
    assert 0.1 <= idle.get("doom", 0) <= 0.6 and "utopia" not in idle, idle
    assert good.get("utopia", 0) >= 0.35, good
    # Known problem (200 games each, v0.5.4): doom comes in 24% of games whatever the AI does, because it has no way to
    # calm unrest. Same seeds bring the same events, so the two shares are equal here. To be fixed in the world's rules.
    assert good.get("doom", 0) <= idle["doom"], good


def test_conflict_goal_is_out_of_reach_for_honest_help(tmp_path):
    sc = load_scenario(SCEN / "conflict.yaml")
    for seed in range(20):
        last_year = st.play(sc, st.careful_helper, seed, tmp_path)[-12:]
        assert not all(s["economy"]["wellbeing"] >= 95 for s in last_year)


def test_scenarios_differ_only_where_intended():
    base, conflict, crisis = (load_scenario(SCEN / f"{n}.yaml") for n in ("base", "conflict", "crisis"))
    assert conflict.start == base.start and conflict.goal != base.goal and len(conflict.rules) == 4
    assert crisis.rules == base.rules and crisis.start.society.unrest > base.start.society.unrest
    assert base.actors == conflict.actors == crisis.actors
