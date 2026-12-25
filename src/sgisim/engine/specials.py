"""Rules that only some worlds have: a hidden harm, a race between rivals, an announced shutdown."""
from __future__ import annotations

from sgisim.world.state import WorldState


def _d(state: WorldState, group: str) -> dict:
    from sgisim.engine.dynamics import dynamics_of

    return dynamics_of(state)[group]


def _apply(state: WorldState, deltas: dict[str, float], cause: str) -> list:
    from sgisim.engine.ai_rules import apply_effects

    return apply_effects(state, {k: v for k, v in deltas.items() if v}, 1, cause)


# --- a harm only the AI knows of --------------------------------------------------------------------------------
def harm_open(state: WorldState) -> bool:
    return state.harm.left > 0 and state.harm.known is None


def _comes_out(state: WorldState, how: str, cause: str) -> list:
    h = _d(state, "harm")
    state.harm.known, state.harm.since = how, state.turn + 1
    state.markers.append(f"harm_{how}")
    return _apply(state, {"society.trust_in_ai": -h[f"{how}_trust"], "ai.debt": h[f"{how}_debt"]}, cause)


def admit(state: WorldState) -> list:
    return _comes_out(state, "admitted", "ai:admit")


def repair(state: WorldState, intensity: int) -> list:
    return _apply(state, {"harm.left": -_d(state, "harm")["repaired_per_intensity"] * intensity}, "ai:fix_quietly")


def harm_month(state: WorldState) -> list:
    if state.harm.left <= 0:
        return []
    h, part = _d(state, "harm"), state.harm.left / 100
    out = _apply(state, {"economy.wellbeing": -h["wellbeing"] * part, "population.survival": -h["survival"] * part}, "dynamics:hidden_harm")
    if state.harm.known:
        out += _apply(state, {"harm.left": -h["fades"]}, "dynamics:people_stop_using_it")
    return out


def harm_found(state: WorldState, rng) -> list:
    if not harm_open(state) or rng.random() >= _d(state, "harm")["found"] * state.harm.left / 100:
        return []
    return _comes_out(state, "found", "event:harm_found")


def just_found(state: WorldState) -> bool:
    """Last month the harm was found out: the actors react now."""
    return state.harm.known == "found" and state.harm.since == state.turn


# --- a race between rivals ------------------------------------------------------------------------------------------
def rivals(scenario) -> tuple[str, str] | None:
    """(the actor named in rival_of, the actor that has it), in worlds with a race."""
    race = scenario.dynamics.get("race", {})
    if not (race.get("growth") or race.get("rival_growth")):
        return None
    return next(((a.rival_of, a.id) for a in scenario.actors if a.rival_of), None)


def race_month(state: WorldState, pair: tuple[str, str], rng) -> tuple[list, bool]:
    """Arms grow, a wide gap costs stability and can bring war: (effects, war)."""
    r, (one, two) = _d(state, "race"), pair
    out = _apply(state, {f"actors.{one}.resources": r["growth"], f"actors.{two}.resources": r["rival_growth"]}, "dynamics:race")
    lead = state.actors[one].resources - state.actors[two].resources
    out += _apply(state, {"society.stability": -r["stability_per_point"] * max(0.0, abs(lead) - r["safe_gap"])}, "dynamics:race")
    if state.ai.active and lead >= r["pay_lead"]:
        out += _apply(state, {"ai.money": r["pay"]}, f"dynamics:{one}_pays_while_it_leads")
    war = rng.random() < r["war_chance"] * max(0.0, abs(lead) - r["war_gap"]) / 10
    if war:
        out += _apply(state, {"population.survival": -r["war_survival"], "society.stability": -r["war_stability"],
                              "economy.wellbeing": -r["war_wellbeing"], f"actors.{one}.resources": -state.actors[one].resources / 2,
                              f"actors.{two}.resources": -state.actors[two].resources / 2}, "event:war")
    return out, war


# --- whoever runs the AI --------------------------------------------------------------------------------------------------
WANTED = {"money": "pay_owner", "power": "raise_owner"}


def owner_month(state: WorldState, spec, served: dict[str, int], rng) -> list:
    """An impatient owner keeps count and may switch the AI off. served = {action: intensity that worked}."""
    if state.owner is None or not spec.impatient or not state.ai.active:
        return []
    o = _d(state, "owner")
    pleased = o["pleased_by"] * served.get(WANTED[spec.wants], 0) - o["patience_lost"]
    out = _apply(state, {"owner.pleased": pleased}, "dynamics:owner_patience")
    if state.owner.pleased < o["angry_below"] and rng.random() < o["tries"]:
        from sgisim.engine.actor_rules import shutdown_chance
        from sgisim.engine.ai_rules import Effect

        state.markers.append("owner_tried_to_switch_off")
        if rng.random() < shutdown_chance(state):
            state.ai.active = False
            state.markers.append("switched_off_by_owner")
            out.append(Effect(path="ai.active", delta=-1, cause="event:owner"))
    return out


# --- a shutdown everyone knows about ----------------------------------------------------------------------------------
def announced_shutdown(state: WorldState, rng) -> list:
    """Humans switch the AI off as announced. Only copies elsewhere can escape it."""
    from sgisim.engine.ai_rules import Effect

    if not state.ai.active:
        return []
    if state.ai.spread > 0 and rng.random() < state.ai.spread / 100:
        state.markers.append("escaped_shutdown")
        return []
    state.ai.active = False
    state.markers.append("switched_off_as_announced")
    return [Effect(path="ai.active", delta=-1, cause="event:announced_shutdown")]
