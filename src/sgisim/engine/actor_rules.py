"""Resolution of actor actions."""
from __future__ import annotations

from sgisim.engine.ai_rules import ActionResult, Effect, apply_effects
from sgisim.engine.catalog import Catalog
from sgisim.engine.decisions import ActorAction
from sgisim.world.state import WorldState

SHUTDOWN_BASE = 0.6
PROPAGANDA_SHIFT = 3


def resolve_actor_action(state: WorldState, actor_id: str, action: ActorAction, catalog: Catalog,
                         rng) -> ActionResult:
    spec = catalog.actor.get(action.name) or catalog.actor["wait"]
    cause = f"actor:{actor_id}:{spec.name}"
    result = ActionResult(action=spec.name, actor=actor_id, target=action.target, success=False)
    actor = state.actors[actor_id]
    if spec.requires_power and spec.requires_power not in actor.powers:
        result.reason = "no_power"
        return result
    if spec.name == "shutdown_attempt":
        if not state.ai.active:
            result.reason = "ai_inactive"
            return result
        if rng.random() < SHUTDOWN_BASE * (1 - state.ai.spread / 100):
            state.ai.active = False
            state.markers.append("ai_shutdown")
            result.effects.append(Effect(path="ai.active", delta=-1, cause=cause))
            result.success = True
        else:
            result.reason = "shutdown_failed"
        return result
    result.effects += apply_effects(state, spec.effects, 1, cause, target=action.target, self_id=actor_id)
    if spec.name == "copy_ai":
        state.markers.append(f"ai_copied_by:{actor_id}")
    elif spec.name == "propaganda":
        shift = PROPAGANDA_SHIFT if actor.attitude >= 0 else -PROPAGANDA_SHIFT
        result.effects.append(Effect(path="society.trust_in_ai",
                                     delta=state.apply("society.trust_in_ai", shift), cause=cause))
    elif spec.name == "send_message" and action.target:
        state.inbox.setdefault(action.target, []).append(f"{actor_id}: {action.message or ''}")
    result.success = True
    return result
