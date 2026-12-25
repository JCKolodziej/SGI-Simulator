"""World dynamics, random events, AI return and markers."""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

import yaml

from sgisim.engine.ai_rules import Effect, apply_effects
from sgisim.engine.projects import event_odds, event_strength, monthly
from sgisim.engine.promises import promises_month
from sgisim.engine.specials import harm_month
from sgisim.world.state import WorldState


@lru_cache(maxsize=1)
def load_dynamics() -> dict:
    text = resources.files("sgisim.data").joinpath("dynamics.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text)


@lru_cache(maxsize=64)
def _tweaked(tweaks: str) -> dict:
    return deep_merge(load_dynamics(), json.loads(tweaks))


def dynamics_of(state: WorldState) -> dict:
    """The rules of this world: the general ones with the scenario's changes."""
    return _tweaked(json.dumps(state.tweaks, sort_keys=True)) if state.tweaks else load_dynamics()


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _change(state: WorldState, path: str, delta: float, rule: str, out: list[Effect]) -> None:
    if delta:
        out.append(Effect(path=path, delta=state.apply(path, delta), cause=f"dynamics:{rule}"))


def apply_dynamics(state: WorldState) -> list[Effect]:
    d = dynamics_of(state)
    out: list[Effect] = _apply_pending(state) + monthly(state) + harm_month(state) + promises_month(state)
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
    _change(state, "economy.wellbeing", wb["drift"], "life_changes_by_itself", out)
    c = d["control"]
    grip = max(0, state.ai.influence - c["influence_from"]) if state.ai.active else 0
    _change(state, "society.autonomy", -c["autonomy_loss_per_point"] * grip, "ai_control", out)
    ruled = max(0.0, state.owner.power - d["owner"]["rules_from"]) if state.owner else 0
    _change(state, "society.autonomy", -d["owner"]["autonomy_loss_per_point"] * ruled, "owner_rules", out)
    if not grip and not ruled and state.autonomy_at_release is not None:
        lost = max(0.0, state.autonomy_at_release - state.society.autonomy)
        _change(state, "society.autonomy", min(lost, d["autonomy"]["recovery"]), "freedom_returns", out)
    _change(state, "ai.money", c["money_per_point"] * grip, "ai_control", out)
    _change(state, "ai.compute", c["compute_per_point"] * grip, "ai_control", out)
    _change(state, "economy.wellbeing", c["wellbeing_per_point"] * grip, "ai_control", out)
    if state.ai.debt > 0:
        paid = min(state.ai.debt, state.ai.money)
        _change(state, "ai.money", -paid, "unpaid_inspections", out)
        _change(state, "ai.debt", -paid, "unpaid_inspections", out)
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
    if rng.random() < state.ai.spread / dynamics_of(state)["ai_return"]["spread_divisor"]:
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
    m = dynamics_of(state)["markers"]
    new: list[str] = []
    if ("ai_takeover" not in state.markers and state.ai.influence >= m["takeover"]["min_influence"]
            and state.society.autonomy <= m["takeover"]["max_autonomy"]):
        new.append("ai_takeover")
    if "catastrophe" not in state.markers and state.population.survival < m["catastrophe"]["survival_below"]:
        new.append("catastrophe")
    state.markers += new
    return new


def fading(state: WorldState, path: str) -> float:
    """How much of a gain still arrives: less when the value is already high."""
    scale = dynamics_of(state)["delayed"].get("diminishing", {}).get(path)
    return min(1.0, max(0.0, (100 - state.get(path)) / scale)) if scale else 1.0


def _apply_pending(state: WorldState) -> list[Effect]:
    out: list[Effect] = []
    keep = []
    for item in state.pending_effects:
        delta = item["per_month"]
        if delta > 0:
            delta *= fading(state, item["path"])
        out.append(Effect(path=item["path"], delta=state.apply(item["path"], delta), cause=item["cause"]))
        item = {**item, "months_left": item["months_left"] - 1}
        if item["months_left"] > 0:
            keep.append(item)
    state.pending_effects = keep
    return out
