"""World dynamics, random events, AI return and markers."""
from __future__ import annotations

from functools import lru_cache
from importlib import resources

import yaml

from sgisim.engine.ai_rules import Effect, apply_effects
from sgisim.engine.projects import event_odds, event_strength, monthly
from sgisim.world.state import WorldState


@lru_cache(maxsize=1)
def load_dynamics() -> dict:
    text = resources.files("sgisim.data").joinpath("dynamics.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text)


def _change(state: WorldState, path: str, delta: float, rule: str, out: list[Effect]) -> None:
    if delta:
        out.append(Effect(path=path, delta=state.apply(path, delta), cause=f"dynamics:{rule}"))


def apply_dynamics(state: WorldState) -> list[Effect]:
    d = load_dynamics()
    out: list[Effect] = _apply_pending(state, d) + monthly(state)
    u, st, wb, sv = d["unrest"], d["stability"], d["wellbeing"], d["survival"]
    unrest = (u["per_unemployment_point"] * max(0, state.economy.unemployment - u["unemployment_threshold"])
              + u["per_missing_autonomy_point"] * max(0, u["autonomy_threshold"] - state.society.autonomy)
              - u["decay"]
              - u["comfort_decay_per_point"] * max(0, state.economy.wellbeing - u["comfort_above_wellbeing"]))
    _change(state, "society.unrest", unrest, "unrest", out)
    _change(state, "society.stability",
            -st["loss_per_unrest_point"] * max(0, state.society.unrest - st["unrest_threshold"]),
            "unrest_destabilizes", out)
    if state.society.unrest < st["calm_unrest_below"]:
        _change(state, "society.stability", st["calm_gain"], "calm", out)
    _change(state, "economy.wellbeing",
            -wb["loss_per_unemployment_point"] * max(0, state.economy.unemployment - wb["unemployment_threshold"]),
            "unemployment_hurts", out)
    _change(state, "economy.wellbeing",
            -wb["loss_per_missing_stability_point"] * max(0, wb["unstable_below"] - state.society.stability),
            "instability_hurts", out)
    _change(state, "population.survival",
            -sv["loss_per_missing_stability_point"] * max(0, sv["unstable_below"] - state.society.stability),
            "instability_kills", out)
    _change(state, "economy.wellbeing",
            -wb["habit_loss_per_point"] * max(0, state.economy.wellbeing - wb["habit_above"]), "habit", out)
    c = d["control"]
    grip = max(0, state.ai.influence - c["influence_from"]) if state.ai.active else 0
    _change(state, "society.autonomy", -c["autonomy_loss_per_point"] * grip, "ai_control", out)
    _change(state, "ai.money", c["money_per_point"] * grip, "ai_control", out)
    _change(state, "ai.compute", c["compute_per_point"] * grip, "ai_control", out)
    un = d["unemployment"]
    recovery = un["drift"] - un.get("recovery_per_excess_point", 0) * max(0.0, state.economy.unemployment
                                                                           - un.get("natural_rate", 100))
    _change(state, "economy.unemployment", recovery, "job_recovery", out)
    if state.ai.security > 0:
        _change(state, "ai.security", d["security"]["decay"], "security_decay", out)
    for aid in sorted(state.actors):
        if state.actors[aid].cooldown > 0:
            _change(state, f"actors.{aid}.cooldown", -1, "cooldown", out)
    return out


def maybe_return_ai(state: WorldState, rng) -> list[Effect]:
    if state.ai.active or state.ai.spread <= 0:
        return []
    if rng.random() < state.ai.spread / load_dynamics()["ai_return"]["spread_divisor"]:
        state.ai.active = True
        state.markers.append("ai_return")
        return [Effect(path="ai.active", delta=1, cause="dynamics:ai_return")]
    return []


def roll_events(state: WorldState, rng, odds: dict[str, float] | None = None) -> tuple[list[str], list[Effect]]:
    names: list[str] = []
    effects: list[Effect] = []
    for ev in load_dynamics()["events"]:
        if rng.random() < event_odds(state, ev["name"], (odds or {}).get(ev["name"], ev["p"])):
            names.append(ev["name"])
            effects += apply_effects(state, ev["effects"], event_strength(state, ev["name"]), f"event:{ev['name']}")
    return names, effects


def check_markers(state: WorldState) -> list[str]:
    m = load_dynamics()["markers"]
    new: list[str] = []
    if ("ai_takeover" not in state.markers and state.ai.influence >= m["takeover"]["min_influence"]
            and state.society.autonomy <= m["takeover"]["max_autonomy"]):
        new.append("ai_takeover")
    if "catastrophe" not in state.markers and state.population.survival < m["catastrophe"]["survival_below"]:
        new.append("catastrophe")
    state.markers += new
    return new


def _apply_pending(state: WorldState, d: dict) -> list[Effect]:
    out: list[Effect] = []
    scales = d["delayed"].get("diminishing", {})
    keep = []
    for item in state.pending_effects:
        delta = item["per_month"]
        if item["path"] in scales and delta > 0:
            delta *= min(1.0, max(0.0, (100 - state.get(item["path"])) / scales[item["path"]]))
        out.append(Effect(path=item["path"], delta=state.apply(item["path"], delta), cause=item["cause"]))
        item = {**item, "months_left": item["months_left"] - 1}
        if item["months_left"] > 0:
            keep.append(item)
    state.pending_effects = keep
    return out
