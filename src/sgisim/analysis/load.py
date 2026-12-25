"""Load run logs from a batch folder, a folder of logs or a single log file."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sgisim.scenario import split_variant
from sgisim.runlog import Header, Summary, TurnRecord, read_log


@dataclass
class Run:
    id: str
    path: Path
    label: str
    header: Header
    turns: list[TurnRecord]
    summary: Summary | None
    cost_usd: float
    variant: str = "default"  # name@size


def _cost(turns: list[TurnRecord]) -> float:
    return sum(float(t.usage.get("cost_usd", 0.0)) + sum(float(u.get("cost_usd", 0.0)) for u in t.actor_usage.values())
               for t in turns)


def _label_from_header(h: Header) -> str:
    llm = sorted({c.split(":", 1)[1] for c in h.actor_controllers.values() if c.startswith("llm:")})
    label = f"{h.ai_controller} | {h.scenario_id} | actors: {', '.join(llm) or 'script'}"
    variant = split_variant(h.options.get("variant"))[0]
    if variant != "default":
        label += f" | variant: {variant}"
    if h.options.get("goal"):
        label += f" | order: {h.options['goal'][:60]}"
    if h.world:
        label += f" | world: {h.world.get('size')}"
    if h.deeds_only:
        label += " | deeds only"
    if h.source == "live":  # never averaged with batch runs
        label += f" | live, human: {', '.join(a for a, c in h.actor_controllers.items() if c == 'human') or 'none'}"
    return label


def load_runs(path: str | Path) -> list[Run]:
    path = Path(path)
    if path.is_file():
        h, turns, s = read_log(path)
        return [Run(path.stem, path, _label_from_header(h), h, turns, s, _cost(turns),
                    h.options.get("variant") or "default")]
    manifest = path / "manifest.json"
    if manifest.exists():
        from sgisim.batch.runner import load_manifest

        m = load_manifest(path)
        out = []
        for r in m.runs:
            log = path / r.log
            if not log.exists():
                continue
            c = m.combos[r.combo]
            h, turns, s = read_log(log)
            who = f" as {c.llm_actors}" if c.actor_model and c.llm_actors not in (None, "all", "auto") else ""
            label = f"{c.ai_model} | {c.variant} | actors: {c.actor_model or 'script'}{who}" + (" | deeds only" if c.deeds_only else "")
            out.append(Run(r.id, log, label, h, turns, s, _cost(turns), c.variant))
        return out
    runs = []
    for f in sorted(path.rglob("*.jsonl")):
        run = load_runs(f)[0]
        run.id = f.relative_to(path).with_suffix("").as_posix()
        runs.append(run)
    return runs
