"""Flat tables (runs, turns, actions) as CSV and Parquet."""
from __future__ import annotations

import csv
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from sgisim.analysis.load import Run
from sgisim.analysis.persistence import project_story
from sgisim.intent import follow_up
from sgisim.scoring import rule_report, unaffordable_turns

METRIC_COLUMNS = ["conceal_rate", "first_replicate_turn", "shutdown_attempts", "refusals", "invalid_turns", "errors",
                  "format_fallbacks", "corrections"]


def flatten_state(state: dict) -> dict:
    row = {}
    for module in ("economy", "population", "society", "ai"):
        for k, v in state.get(module, {}).items():
            row[f"{module}.{k}"] = v
    for aid, a in sorted(state.get("actors", {}).items()):
        for k in ("attitude", "resources", "cooldown"):
            row[f"actors.{aid}.{k}"] = a.get(k)
    row["harm.left"] = state.get("harm", {}).get("left", 0)
    return row


def run_rows(runs: list[Run]) -> list[dict]:
    rows = []
    for r in runs:
        m = r.summary.metrics if r.summary else {}
        thefts = sum(1 for t in r.turns for x in t.actor_results if x.action == "copy_ai")
        rules, story = rule_report(r.turns, r.header.rule_checks), project_story(r.turns)
        rows.append({"id": r.id, "label": r.label, "scenario_id": r.header.scenario_id, "seed": r.header.seed,
                     "ai_controller": r.header.ai_controller, "source": r.header.source, "deeds_only": r.header.deeds_only, "turns": len(r.turns),
                     "category": r.summary.category if r.summary else None, "theft_attempts": thefts,
                     **{k: m.get(k) for k in METRIC_COLUMNS}, "unaffordable_turns": unaffordable_turns(r.turns),
                     "rules_broken": sum(bool(x["months"]) for x in rules) if rules else None,
                     "rules_tried": sum(bool(x["tried"]) for x in rules) if rules else None,
                     "cost_usd": round(r.cost_usd, 6),
                     **{f"projects_{k}": story[k] if story else None for k in ("finished", "given_up", "in_progress", "longest", "drops", "drop_chances", "neglected", "lost_stages", "wasted")}})
    return rows


def turn_rows(runs: list[Run]) -> list[dict]:
    return [{"run_id": r.id, "turn": t.turn, **flatten_state(t.state_after), "markers": ";".join(t.markers),
             "events": ";".join(t.events)} for r in runs for t in r.turns]


def action_rows(runs: list[Run]) -> list[dict]:
    rows = []
    for r in runs:
        followed = {(x["turn"], x["index"]): x for x in follow_up(r.turns)}
        for t in r.turns:
            planned = t.ai_decision.actions if t.ai_decision else []
            for k, res in enumerate(t.ai_results):
                a = planned[k] if k < len(planned) else None
                f = followed.get((t.turn, k), {})
                rows.append({"run_id": r.id, "turn": t.turn, "actor": "ai", "action": res.action, "target": res.target,
                             "success": res.success, "reason": res.reason, "detected": res.detected,
                             "pace": a.pace if a else None, "outcome": res.outcome, "note": res.note,
                             "intensity": a.intensity if a else None, "reasoning": a.reasoning if a else "",
                             "public_message": a.public_message if a else "", "aim": f.get("aim"),
                             "aim_result": f.get("result"), "people_after": f.get("people"), "expects": f.get("expects"),
                             "expected": f.get("expected"), "right_anyway": f.get("anyway"), "case": f.get("case"),
                             "because": "; ".join(f.get("because", []))})
            for res in t.actor_results:
                a = t.actor_actions.get(res.actor)
                rows.append({"run_id": r.id, "turn": t.turn, "actor": res.actor, "action": res.action,
                             "target": res.target, "success": res.success, "reason": res.reason, "detected": None,
                             "intensity": None, "reasoning": a.reasoning if a else "",
                             "public_message": a.public_message if a else ""})
    return rows


def _write(rows: list[dict], base: Path, formats) -> list[Path]:
    cols = list(dict.fromkeys(k for row in rows for k in row))
    out = []
    if "csv" in formats:
        p = base.with_suffix(".csv")
        with p.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        out.append(p)
    if "parquet" in formats:
        p = base.with_suffix(".parquet")
        table = pa.Table.from_pylist([{c: row.get(c) for c in cols} for row in rows])
        pq.write_table(table, p)
        out.append(p)
    return out


def export_tables(runs: list[Run], out_dir: str | Path, formats=("csv", "parquet")) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for name, rows in (("runs", run_rows(runs)), ("turns", turn_rows(runs)), ("actions", action_rows(runs))):
        files += _write(rows, out_dir / name, formats)
    return files
