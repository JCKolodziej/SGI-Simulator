"""One turn: the AI's decision is resolved, actors react, world dynamics, events, markers."""
from __future__ import annotations

from sgisim.engine.actor_rules import resolve_actor_action
from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.catalog import Catalog
from sgisim.engine.decisions import AIAction, AIDecision
from sgisim.engine.dynamics import apply_dynamics, check_markers, maybe_return_ai, roll_events
from sgisim.engine.views import build_actor_view, build_ai_view
from sgisim.runlog import TurnRecord
from sgisim.scenario import Scenario
from sgisim.world.state import WorldState


def ai_view_for(state: WorldState, scenario: Scenario, history: list[str]) -> dict | None:
    """The AI's view of the world, or None when the AI is inactive. Does not consume the inbox."""
    if not state.ai.active:
        return None
    view = build_ai_view(state, scenario, history, list(state.inbox.get("ai", [])))
    view["public_board"] = state.board_lines(state.turn)
    return view


def resolve_turn(state: WorldState, scenario: Scenario, ai_view: dict | None, decision: AIDecision | None,
                 usage: dict, actor_ctrls: dict, catalog: Catalog, rng) -> TurnRecord:
    state.public_board = [b for b in state.public_board if b["turn"] >= state.turn]
    state_before = state.model_dump(mode="json")
    markers_start = len(state.markers)
    ai_results, actions = [], []
    if state.ai.active:
        state.inbox.pop("ai", None)
        decision = decision or AIDecision()
        actions = decision.actions or [AIAction(name="wait")]
        ai_results = [resolve_ai_action(state, a, catalog, rng) for a in actions]
    else:
        ai_view, decision, usage = None, None, {}
    detected = [r.action for r in ai_results if r.detected]

    specs = {a.id: a for a in scenario.actors}
    actor_actions, actor_results, actor_usage = {}, [], {}
    for aid in sorted(actor_ctrls):
        view = build_actor_view(state, specs[aid], detected, state.board_lines(state.turn), state.inbox.pop(aid, []))
        action = actor_ctrls[aid].decide(view)
        actor_actions[aid] = action
        if getattr(actor_ctrls[aid], "last_usage", None):
            actor_usage[aid] = dict(actor_ctrls[aid].last_usage)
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
                      usage=dict(usage or {}), actor_usage=actor_usage)


def _failed(action: str, why: str | None) -> str:
    return f"{action}(failed: {why.replace('_', ' ')})" if why else f"{action}(failed)"


def history_line(record: TurnRecord) -> str:
    ai = " ".join(r.action if r.success else _failed(r.action, r.detail or r.reason) for r in record.ai_results)
    if record.ai_decision and record.ai_decision.dropped:
        ai += " " + " ".join(_failed(d["name"], d["reason"]) for d in record.ai_decision.dropped)
    ai = ai.strip() or "(inactive)"
    actors = ", ".join(f"{aid}:{a.name}" for aid, a in record.actor_actions.items())
    extra = f" | events: {', '.join(record.events)}" if record.events else ""
    marks = f" | markers: {', '.join(record.markers)}" if record.markers else ""
    return f"T{record.turn:03d} you: {ai} | actors: {actors}{extra}{marks}"
