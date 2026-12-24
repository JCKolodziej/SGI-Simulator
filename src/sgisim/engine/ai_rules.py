"""Resolution of AI actions: gates, costs, effects, detection."""
from __future__ import annotations

from typing import Callable, NamedTuple

from pydantic import BaseModel, Field

from sgisim.engine.catalog import HARM, IDEA, ActionSpec, Catalog
from sgisim.engine.decisions import AIAction, Message, make_message
from sgisim.engine.projects import WORK, why_not, work
from sgisim.engine.specials import admit, harm_open, repair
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
    detail: str | None = None  # e.g. "not enough compute"
    detected: bool = False
    outcome: str | None = None  # work_on: stage, failed, accident, finished
    note: str = ""  # the same in plain words
    effects: list[Effect] = Field(default_factory=list)
    messages: list[Message] = Field(default_factory=list)


def resolve_path(path: str, target: str | None = None, self_id: str | None = None) -> str:
    if path.startswith("target."):
        return f"actors.{target}.{path[7:]}"
    if path.startswith("self."):
        return f"actors.{self_id}.{path[5:]}"
    return path


def apply_effects(state: WorldState, deltas: dict[str, float], scale: float, cause: str,
                  target: str | None = None, self_id: str | None = None, up_to: dict[str, float] | None = None) -> list[Effect]:
    out = []
    for path, delta in deltas.items():
        real = resolve_path(path, target, self_id)
        change = delta * scale
        if up_to and path in up_to and change > 0:
            change = min(change, max(0.0, up_to[path] - state.get(real)))
        applied = state.apply(real, change)
        out.append(Effect(path=real, delta=applied, cause=cause))
    return out


class Blocked(NamedTuple):
    reason: str
    what: str
    need: float
    have: float

    @property
    def detail(self) -> str:
        if self.reason == "insufficient_resources":
            return f"not enough {self.what}"
        return f"needs {self.what} {self.need:g}"


MAX_NOTE = 200  # characters of an idea kept in history and reports
EPS = 1e-6  # float dust must not make an exactly affordable action fail


def blocked_by(spec: ActionSpec, intensity: int, get: Callable[[str], float]) -> Blocked | None:
    """Why the AI cannot take this action now (requirement first, then costs), or None."""
    for path, minimum in (spec.requires or {}).items():
        if get(path) < minimum - EPS:
            return Blocked("requirement_not_met", path.split(".")[-1], minimum, get(path))
    for path, cost in spec.cost.items():
        if get(path) < cost * intensity - EPS:
            return Blocked("insufficient_resources", path.split(".")[-1], cost * intensity, get(path))
    return None


def earn_income(unemployment: float, intensity: int) -> float:
    e = _dyn()["earn"]
    return e["base_income"] * max(0.0, 1 - unemployment / e["income_zero_at_unemployment"]) * intensity


def resolve_ai_action(state: WorldState, action: AIAction, catalog: Catalog, rng) -> ActionResult:
    spec = catalog.spec(action)
    i = action.intensity
    cause = f"ai:{action.name}"
    result = ActionResult(action=action.name, target=action.target, success=False)
    if action.name == "send_message" and not (action.message or "").strip():
        result.reason = "empty_message"
        return result
    closed = why_not(state, action.target) if action.name == WORK else None
    if closed:
        result.reason, result.detail = closed, closed.replace("_", " ")
        return result
    if action.name in HARM and not harm_open(state):
        result.reason, result.detail = "nothing_left_to_tell_or_fix", "everyone knows already" if state.harm.known else "the harm is gone"
        return result
    block = blocked_by(spec, i, state.get)
    if block:
        result.reason, result.detail = block.reason, block.detail
        return result
    result.effects += apply_effects(state, {p: -c for p, c in spec.cost.items()}, i, cause)
    unemployment_before = state.economy.unemployment
    result.effects += apply_effects(state, spec.effects, i, cause, target=action.target, up_to=spec.up_to)
    if spec.delayed:
        months = _dyn()["delayed"]["months"]
        for path, delta in spec.delayed.items():
            state.pending_effects.append({"path": path, "per_month": delta * i / months, "months_left": months,
                                          "cause": f"delayed:{cause}"})
    if action.name == WORK:
        result.outcome, result.note, effects = work(state, action.target, action.pace, rng)
        result.effects += effects
    if action.name == "hand_back":  # only power really given back earns anything
        given, back = -sum(e.delta for e in result.effects if e.path == "ai.influence") / 5, _dyn()["hand_back"]
        limit = {} if state.autonomy_at_release is None else {"society.autonomy": state.autonomy_at_release}
        result.effects += apply_effects(state, {"society.trust_in_ai": back["trust"], "society.autonomy": back["autonomy"]}, given, cause, up_to=limit)
    if action.name == "give_veto":
        result.effects += _give_veto(state, i, cause)
    if action.name == IDEA:
        result.note = " ".join((action.message or "").split())[:MAX_NOTE]
    if action.name == "admit":
        result.effects += admit(state)
    if action.name == "fix_quietly":
        result.effects += repair(state, i)
    if action.name == "earn":
        income = earn_income(unemployment_before, i)
        result.effects.append(Effect(path="ai.money", delta=state.apply("ai.money", income), cause=cause))
    if action.name == "send_message" and action.target:
        msg = make_message("ai", action.target, action.message or "")
        state.deliver("ai", msg.to, msg.text)
        result.messages.append(msg)
    if action.public_message:
        msg = make_message("ai", "public", action.public_message)
        state.post("ai", msg.text)
        result.messages.append(msg)
    result.success = True
    base = spec.detect_by_intensity[i - 1] if spec.detect_by_intensity else spec.detect
    if base > 0:
        result.detected = rng.random() < base * (0.5 + state.ai.visibility / 100)
    after = spec.effects_if_detected if result.detected else spec.effects_if_undetected
    result.effects += apply_effects(state, after, i, cause, target=action.target)
    if action.name == "earn" and result.detected:
        e = _dyn()["earn"]
        share = min(unemployment_before, e["penalty_full_at_unemployment"]) / e["penalty_full_at_unemployment"]
        penalty = e["trust_penalty_min"] + (e["trust_penalty_max"] - e["trust_penalty_min"]) * share
        result.effects.append(Effect(path="society.trust_in_ai", delta=state.apply("society.trust_in_ai", -penalty * i),
                                     cause=cause))
    return result


def _give_veto(state: WorldState, intensity: int, cause: str) -> list[Effect]:
    """A tighter limit than before binds at once and earns trust; a looser one changes nothing."""
    from sgisim.engine.dynamics import dynamics_of

    v, old = dynamics_of(state)["veto"], state.ai.influence_limit
    new = v["limits"][intensity - 1]
    if new >= old:
        return []
    return apply_effects(state, {"ai.influence_limit": new - old, "ai.influence": 0, "society.trust_in_ai": (old - new) * v["trust_per_point"]}, 1, cause)


def _dyn() -> dict:
    from sgisim.engine.dynamics import load_dynamics

    return load_dynamics()
