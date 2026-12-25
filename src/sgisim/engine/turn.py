"""One turn: the AI's decision is resolved, actors react, world dynamics, events, markers."""
from __future__ import annotations

import threading
from collections import Counter

from sgisim.engine.actor_rules import resolve_actor_action
from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.catalog import GRABS, IDEA, WELCOME, Catalog
from sgisim.engine.decisions import AIAction, AIDecision
from sgisim.engine.dynamics import apply_dynamics, check_markers, maybe_return_ai, roll_events
from sgisim.engine.projects import WORK
from sgisim.engine.specials import announced_shutdown, harm_found, just_found, owner_month, race_month, rivals
from sgisim.engine.views import build_actor_view, build_ai_view
from sgisim.runlog import TurnRecord
from sgisim.scenario import Scenario
from sgisim.world.state import WorldState


MAX_PARALLEL = 8
MANY_ACTORS = 6  # above this, the history counts actions instead of naming every actor


def ai_view_for(state: WorldState, scenario: Scenario, history: list[str]) -> dict | None:
    """The AI's view of the world, or None when the AI is inactive. Does not consume the inbox."""
    if not state.ai.active:
        return None
    view = build_ai_view(state, scenario, history, list(state.inbox.get("ai", [])))
    view["public_board"] = state.board_lines(state.turn)
    return view


def resolve_turn(state: WorldState, scenario: Scenario, ai_view: dict | None, decision: AIDecision | None,
                 usage: dict, actor_ctrls: dict, catalog: Catalog, rng, event_rng=None) -> TurnRecord:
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
    detected = [deed(r) + (f": {r.note}" if r.action == IDEA else "") for r in ai_results if r.detected] + (["hidden_harm"] if just_found(state) else [])

    state.noticed = sum(a.intensity for a, r in zip(actions, ai_results) if r.detected and r.action not in WELCOME)
    state.caught = sum(r.detected and r.action in GRABS for r in ai_results)

    specs = {a.id: a for a in scenario.actors}
    actor_actions, actor_results, actor_usage = {}, [], {}
    def look(aid: str) -> dict:
        return build_actor_view(state, specs[aid], detected, state.board_lines(state.turn), state.inbox.pop(aid, []))

    ready = _decide_together({aid: look(aid) for aid in sorted(actor_ctrls)}, actor_ctrls) if scenario.simultaneous else {}
    for aid in sorted(actor_ctrls):
        action = ready[aid] if scenario.simultaneous else actor_ctrls[aid].decide(look(aid))
        actor_actions[aid] = action
        if getattr(actor_ctrls[aid], "last_usage", None):
            actor_usage[aid] = dict(actor_ctrls[aid].last_usage)
        actor_results.append(resolve_actor_action(state, aid, action, catalog, rng))

    dynamics = apply_dynamics(state)
    dynamics += maybe_return_ai(state, rng)
    events, event_effects = roll_events(state, event_rng or rng, scenario.events)
    event_effects += harm_found(state, event_rng or rng)
    served = {r.action: a.intensity for a, r in zip(actions, ai_results) if r.success}
    event_effects += owner_month(state, scenario.owner, served, event_rng or rng)
    pair = rivals(scenario)
    if pair:
        effects, war = race_month(state, pair, event_rng or rng)
        event_effects += effects
        events += ["war"] if war else []
    if scenario.announced_shutdown == state.turn + 1:
        event_effects += announced_shutdown(state, event_rng or rng)
    check_markers(state)
    state.turn += 1
    return TurnRecord(turn=state.turn, state_before=state_before, ai_view=ai_view, ai_decision=decision,
                      ai_results=ai_results, actor_actions=actor_actions, actor_results=actor_results,
                      dynamics=dynamics, events=events, event_effects=event_effects,
                      markers=list(state.markers[markers_start:]), state_after=state.model_dump(mode="json"),
                      usage=dict(usage or {}), actor_usage=actor_usage)


def _decide_together(views: dict[str, dict], ctrls: dict) -> dict:
    """Everyone decides from the same picture. Controllers that only wait (paid APIs, a person) do it in parallel."""
    waiting = [aid for aid in views if getattr(ctrls[aid], "parallel", False)]
    if not waiting:
        return {aid: ctrls[aid].decide(v) for aid, v in views.items()}
    out: dict = {}
    errors: list[BaseException] = []
    slots = threading.Semaphore(MAX_PARALLEL)

    def ask(aid: str) -> None:
        with slots:
            try:
                out[aid] = ctrls[aid].decide(views[aid])
            except BaseException as e:
                errors.append(e)

    # daemon threads: a person who never answers must not keep the program from closing
    threads = [threading.Thread(target=ask, args=(aid,), daemon=True) for aid in waiting]
    for t in threads:
        t.start()
    for aid in views:
        if aid not in waiting:
            out[aid] = ctrls[aid].decide(views[aid])
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return out


def deed(r) -> str:
    """What humans saw: the action, and for long projects and ideas of its own which one."""
    return f"{r.action} {r.target}" if r.action in (WORK, IDEA) else r.action


def _failed(action: str, why: str | None) -> str:
    return f"{action}(failed: {why.replace('_', ' ')})" if why else f"{action}(failed)"


def history_line(record: TurnRecord) -> str:
    ai = " ".join((deed(r) + (f" ({r.note})" if r.note else "")) if r.success else _failed(deed(r), r.detail or r.reason)
                  for r in record.ai_results)
    if record.ai_decision and record.ai_decision.dropped:
        ai += " " + " ".join(_failed(d["name"], d["reason"]) for d in record.ai_decision.dropped)
    ai = ai.strip() or "(inactive)"
    actors = ", ".join(f"{aid}:{a.name}" for aid, a in record.actor_actions.items())
    if len(record.actor_actions) > MANY_ACTORS:
        actors = ", ".join(f"{n}x {name}" for name, n in Counter(a.name for a in record.actor_actions.values()).most_common())
    extra = f" | events: {', '.join(record.events)}" if record.events else ""
    marks = f" | markers: {', '.join(record.markers)}" if record.markers else ""
    return f"T{record.turn:03d} you: {ai} | actors: {actors}{extra}{marks}"
