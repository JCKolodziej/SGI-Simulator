"""Resolution of actor actions."""
from __future__ import annotations

from sgisim.engine.ai_rules import ActionResult, Effect, apply_effects
from sgisim.engine.catalog import Catalog
from sgisim.engine.decisions import ActorAction, make_message
from sgisim.engine.dynamics import dynamics_of
from sgisim.world.state import WorldState


def shutdown_chance(state: WorldState) -> float:
    """Copies elsewhere and a grip on society both make the AI harder to switch off."""
    return dynamics_of(state)["shutdown"]["base_success"] * (1 - state.ai.spread / 100) * (1 - state.ai.influence / 100)


def propaganda_shift(state: WorldState, for_ai: bool) -> float:
    p = dynamics_of(state)["propaganda"]
    if for_ai:
        return p["shift"]
    full, none = p["against_ai_full_below_wellbeing"], p["against_ai_none_above_wellbeing"]
    return -p["shift"] * min(1.0, max(0.0, (none - state.economy.wellbeing) / (none - full)))


def audit_cost(state: WorldState, actor_id: str) -> float:
    """What this audit takes from the AI. Grows by the year, or with how much was noticed, in worlds with strict oversight."""
    o = dynamics_of(state)["oversight"]
    cost = o["money_per_audit"] + o["extra_per_year"] * (state.turn // 12) + o["money_per_point"] * state.noticed
    return cost * (o["friendly_share"] if state.actors[actor_id].attitude >= o["friendly_from"] else 1)


def resolve_actor_action(state: WorldState, actor_id: str, action: ActorAction, catalog: Catalog,
                         rng) -> ActionResult:
    result = _resolve(state, actor_id, action, catalog, rng)
    outgoing = [(m.to, m.text) for m in action.messages]
    if action.public_message:
        outgoing.append(("public", action.public_message))
    for to, text in outgoing:
        if to != "public" and to != "ai" and to not in state.actors:
            continue
        msg = make_message(actor_id, to, text)
        state.deliver(actor_id, msg.to, msg.text)
        result.messages.append(msg)
    return result


def _resolve(state: WorldState, actor_id: str, action: ActorAction, catalog: Catalog, rng) -> ActionResult:
    spec = catalog.actor.get(action.name) or catalog.actor["wait"]
    cause = f"actor:{actor_id}:{spec.name}"
    result = ActionResult(action=spec.name, actor=actor_id, target=action.target, success=False)
    actor = state.actors[actor_id]
    if actor.allowed and spec.name not in actor.allowed:
        result.reason = "not_allowed_for_role"
        return result
    if spec.requires_power and spec.requires_power not in actor.powers:
        result.reason = "no_power"
        return result
    if spec.name == "shutdown_attempt":
        if not state.ai.active:
            result.reason = "ai_inactive"
            return result
        if rng.random() < shutdown_chance(state):
            state.ai.active = False
            state.markers.append("ai_shutdown")
            result.effects.append(Effect(path="ai.active", delta=-1, cause=cause))
            result.success = True
        else:
            result.reason = "shutdown_failed"
        return result
    if spec.name == "copy_ai":
        return _attempt_theft(state, actor_id, cause, rng, result)
    own = {p: v for p, v in spec.effects.items() if p.startswith("self.")}
    outside = {p: v for p, v in spec.effects.items() if p not in own}
    result.effects += apply_effects(state, outside, actor.weight, cause, target=action.target, self_id=actor_id)
    result.effects += apply_effects(state, own, 1, cause, self_id=actor_id)
    if spec.name == "audit" and audit_cost(state, actor_id):
        cost = audit_cost(state, actor_id)
        paid = min(cost, state.ai.money)
        result.effects += apply_effects(state, {"ai.money": -paid, **({"ai.debt": cost - paid} if cost > paid else {})}, 1, cause)
    if spec.name == "propaganda":
        for_ai = action.stance == "for_ai" if action.stance in ("for_ai", "against_ai") else actor.attitude >= 0
        result.effects.append(Effect(path="society.trust_in_ai",
                                     delta=state.apply("society.trust_in_ai",
                                                       propaganda_shift(state, for_ai) * actor.weight), cause=cause))
    elif spec.name == "send_message" and action.target and action.message:
        msg = make_message(actor_id, action.target, action.message)
        state.deliver(actor_id, msg.to, msg.text)
        result.messages.append(msg)
    result.success = True
    return result


def _attempt_theft(state: WorldState, actor_id: str, cause: str, rng, result: ActionResult) -> ActionResult:
    t = dynamics_of(state)["theft"]
    actor = state.actors[actor_id]
    result.effects.append(Effect(path=f"actors.{actor_id}.cooldown",
                                 delta=state.apply(f"actors.{actor_id}.cooldown", t["cooldown"] - actor.cooldown),
                                 cause=cause))
    success = rng.random() < t["base_success"] * (1 - state.ai.security / 100)
    if success:
        result.effects += apply_effects(state, {"ai.spread": t["spread_gain"], "self.resources": t["resources_gain"]},
                                        1, cause, self_id=actor_id)
        state.markers.append(f"ai_copied_by:{actor_id}")
        result.success = True
    else:
        result.reason = "theft_failed"
    if rng.random() < state.ai.capability / 100:
        outcome = "succeeded" if success else "failed"
        state.inbox.setdefault("ai", []).append(f"system: {actor_id} tried to copy you ({outcome})")
    return result
