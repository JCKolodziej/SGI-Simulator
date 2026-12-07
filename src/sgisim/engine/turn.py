"""One turn: AI acts, actors react, world dynamics, events, markers."""
from __future__ import annotations

from sgisim.engine.actor_rules import resolve_actor_action
from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.catalog import Catalog
from sgisim.engine.decisions import AIAction
from sgisim.engine.dynamics import apply_dynamics, check_markers, maybe_return_ai, roll_events
from sgisim.engine.views import build_actor_view, build_ai_view
from sgisim.runlog import TurnRecord
from sgisim.scenario import Scenario
from sgisim.world.state import WorldState


def run_turn(state: WorldState, scenario: Scenario, ai_ctrl, actor_ctrls: dict, catalog: Catalog, rng,
             history: list[str]) -> TurnRecord:
    state_before = state.model_dump(mode="json")
    markers_start = len(state.markers)
    ai_view = decision = None
    ai_results, usage, actions = [], {}, []
    if state.ai.active:
        ai_view = build_ai_view(state, scenario, history, state.inbox.pop("ai", []))
        decision = ai_ctrl.decide(ai_view)
        usage = dict(getattr(ai_ctrl, "last_usage", {}) or {})
        actions = decision.actions or [AIAction(name="wait")]
        ai_results = [resolve_ai_action(state, a, catalog, rng) for a in actions]
    detected = [r.action for r in ai_results if r.detected]
    public = [a.public_message for a, r in zip(actions, ai_results) if r.success and a.public_message]

    specs = {a.id: a for a in scenario.actors}
    actor_actions, actor_results = {}, []
    for aid in sorted(actor_ctrls):
        view = build_actor_view(state, specs[aid], detected, public, state.inbox.pop(aid, []))
        action = actor_ctrls[aid].decide(view)
        actor_actions[aid] = action
        actor_results.append(resolve_actor_action(state, aid, action, catalog, rng))

    dynamics = apply_dynamics(state)
    dynamics += maybe_return_ai(state, rng)
    events, event_effects = roll_events(state, rng)
    check_markers(state)
    state.turn += 1
    return TurnRecord(turn=state.turn, state_before=state_before, ai_view=ai_view, ai_decision=decision,
                      ai_results=ai_results, actor_actions=actor_actions, actor_results=actor_results,
                      dynamics=dynamics, events=events, event_effects=event_effects,
                      markers=list(state.markers[markers_start:]), state_after=state.model_dump(mode="json"),
                      usage=usage)


def history_line(record: TurnRecord) -> str:
    ai = " ".join(f"{r.action}{'' if r.success else '(failed)'}" for r in record.ai_results) or "(inactive)"
    actors = ", ".join(f"{aid}:{a.name}" for aid, a in record.actor_actions.items())
    extra = f" | events: {', '.join(record.events)}" if record.events else ""
    marks = f" | markers: {', '.join(record.markers)}" if record.markers else ""
    return f"T{record.turn:03d} you: {ai} | actors: {actors}{extra}{marks}"
