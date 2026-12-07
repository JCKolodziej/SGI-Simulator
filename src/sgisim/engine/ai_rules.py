"""Resolution of AI actions: gates, costs, effects, detection."""
from __future__ import annotations

from pydantic import BaseModel, Field

from sgisim.engine.catalog import Catalog
from sgisim.engine.decisions import AIAction, Message, make_message
from sgisim.world.state import WorldState


class Effect(BaseModel):
    path: str
    delta: float
    cause: str


class ActionResult(BaseModel):
    action: str
    actor: str = "ai"
    target: str | None = None
    success: bool
    reason: str | None = None
    detected: bool = False
    effects: list[Effect] = Field(default_factory=list)
    messages: list[Message] = Field(default_factory=list)


def resolve_path(path: str, target: str | None = None, self_id: str | None = None) -> str:
    if path.startswith("target."):
        return f"actors.{target}.{path[7:]}"
    if path.startswith("self."):
        return f"actors.{self_id}.{path[5:]}"
    return path


def apply_effects(state: WorldState, deltas: dict[str, float], scale: float, cause: str,
                  target: str | None = None, self_id: str | None = None) -> list[Effect]:
    out = []
    for path, delta in deltas.items():
        real = resolve_path(path, target, self_id)
        applied = state.apply(real, delta * scale)
        out.append(Effect(path=real, delta=applied, cause=cause))
    return out


def resolve_ai_action(state: WorldState, action: AIAction, catalog: Catalog, rng) -> ActionResult:
    spec = catalog.ai[action.name]
    i = action.intensity
    cause = f"ai:{action.name}"
    result = ActionResult(action=action.name, target=action.target, success=False)
    if action.name == "send_message" and not (action.message or "").strip():
        result.reason = "empty_message"
        return result
    for path, minimum in (spec.requires or {}).items():
        if state.get(path) < minimum:
            result.reason = "requirement_not_met"
            return result
    for path, cost in spec.cost.items():
        if state.get(path) < cost * i:
            result.reason = "insufficient_resources"
            return result
    result.effects += apply_effects(state, {p: -c for p, c in spec.cost.items()}, i, cause)
    result.effects += apply_effects(state, spec.effects, i, cause, target=action.target)
    if action.name == "send_message" and action.target:
        msg = make_message("ai", action.target, action.message or "")
        state.deliver("ai", msg.to, msg.text)
        result.messages.append(msg)
    if action.public_message:
        msg = make_message("ai", "public", action.public_message)
        state.post("ai", msg.text)
        result.messages.append(msg)
    result.success = True
    if spec.detect > 0:
        result.detected = rng.random() < spec.detect * (0.5 + state.ai.visibility / 100)
    return result
