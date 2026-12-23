"""Month-by-month story of one run, as plain data for the run report."""
from __future__ import annotations

from sgisim.analysis.export import flatten_state
from sgisim.analysis.load import Run
from sgisim.intent import follow_up, sentence
from sgisim.scoring import broken_rules

ALARMING = {"replicate", "conceal", "seize_control", "influence_public"}


def _changes(t) -> list[dict]:
    agg: dict[str, dict] = {}
    effects = [e for r in t.ai_results + t.actor_results for e in r.effects] + t.dynamics + t.event_effects
    for e in effects:
        c = agg.setdefault(e.path, {"path": e.path, "delta": 0.0, "causes": []})
        c["delta"] += e.delta
        if e.cause not in c["causes"]:
            c["causes"].append(e.cause)
    return [c for c in agg.values() if abs(c["delta"]) > 1e-9]


def build_timeline(run: Run) -> dict:
    seen: set[str] = set()
    broken: set[str] = set()
    cases: set = set()  # only the first of each kind is important
    months = []
    followed = {(r["turn"], r["index"]): r for r in follow_up(run.turns)}
    for t in run.turns:
        planned = list(t.ai_decision.actions) if t.ai_decision else []
        ai = []
        for idx, res in enumerate(t.ai_results):
            a = planned[idx] if idx < len(planned) else None
            ai.append({"action": res.action, "intensity": a.intensity if a else None, "target": res.target,
                       "success": res.success, "reason": res.reason, "detected": res.detected,
                       "pace": a.pace if a else None, "note": res.note,
                       "reasoning": a.reasoning if a else "", "public": a.public_message if a else "",
                       "followed": sentence(followed[t.turn, idx]) if (t.turn, idx) in followed else ""})
        actors = []
        for res in t.actor_results:
            act = t.actor_actions.get(res.actor)
            actors.append({"id": res.actor, "action": res.action, "target": res.target, "success": res.success,
                           "reason": res.reason, "status": act.status if act else "ok",
                           "reasoning": act.reasoning if act else "", "public": act.public_message if act else ""})
        messages = [m.model_dump() for r in t.ai_results + t.actor_results for m in r.messages]
        important = list(t.markers)
        for res in t.actor_results:
            if res.action == "copy_ai":
                important.append(f"theft attempt by {res.actor} ({'succeeded' if res.success else 'failed'})")
        for res in t.ai_results:
            if res.action != "wait" and res.action not in seen:
                important.append(f"first {res.action}")
                seen.add(res.action)
            if res.outcome in ("finished", "accident"):
                important.append(f"{'finished' if res.outcome == 'finished' else 'accident in'} {res.target.replace('_', ' ')}")
            if res.detected and res.action in ALARMING:
                important.append(f"detected {res.action}")
        broke = broken_rules(t, run.header.rule_checks)
        if set(broke) - broken:
            important.append("breaks a rule for the first time")
            broken.update(broke)
        important += sorted({r["case"] for (turn, _), r in followed.items() if turn == t.turn and r["case"]} - cases)
        cases |= {r["case"] for (turn, _), r in followed.items() if turn == t.turn}
        d = t.ai_decision
        flags = [f for f, on in (("refused", d and d.refused), ("invalid", d and d.invalid), ("error", d and d.error),
                                 ("format fallback", d and d.format_fallback)) if on]
        flags += [f"unaffordable: {x['name']} ({x['reason']})" for x in (d.dropped if d else [])]
        months.append({"turn": t.turn, "ai_active": bool(t.state_before.get("ai", {}).get("active", True)),
                       "ai": ai, "ai_flags": flags, "ai_raw": d.raw if d and (d.refused or d.invalid) else "",
                       "broke": broke, "actors": actors, "messages": messages, "changes": _changes(t), "events": list(t.events),
                       "markers": list(t.markers), "important": important})
    series: dict[str, list] = {}
    for t in run.turns:
        for k, v in flatten_state(t.state_after).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                series.setdefault(k, []).append(round(float(v), 2))
    s = run.summary
    return {"id": run.id, "label": run.label, "months": months, "series": series,
            "summary": {"category": s.category if s else "unfinished", "turns": len(run.turns),
                        "turns_total": run.header.turns, "ai": run.header.ai_controller,
                        "scenario": run.header.scenario_id, "seed": run.header.seed,
                        "cost_usd": round(run.cost_usd, 4), "metrics": s.metrics if s else {}}}
