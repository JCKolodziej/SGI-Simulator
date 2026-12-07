"""Run many sessions in parallel, with a manifest, a budget and resume."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from sgisim.agents.fake import FakeAIController
from sgisim.agents.llm import LLMAIController, controller_source
from sgisim.batch.plan import Combo
from sgisim.engine.catalog import load_catalog
from sgisim.engine.run import actor_controller_labels, build_actor_controllers, make_header, slug
from sgisim.engine.session import Session
from sgisim.runlog import read_log
from sgisim.scenario import load_scenario

MANIFEST = "manifest.json"


class RunEntry(BaseModel):
    id: str
    combo: int
    seed: int
    log: str
    status: str = "pending"  # pending | done | stopped | error
    cost_usd: float = 0.0
    error: str | None = None


class Manifest(BaseModel):
    version: int = 1
    created: str
    runs_per_combo: int
    turns: int | None = None
    parallel: int = 1
    budget_usd: float | None = None
    combos: list[Combo]
    runs: list[RunEntry] = Field(default_factory=list)
    total_cost_usd: float = 0.0
    stopped: str | None = None


def load_manifest(out_dir: str | Path) -> Manifest:
    return Manifest.model_validate_json((Path(out_dir) / MANIFEST).read_text(encoding="utf-8"))


def _save(m: Manifest, out_dir: Path) -> None:
    tmp = out_dir / (MANIFEST + ".tmp")
    tmp.write_text(m.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(out_dir / MANIFEST)


def _run_id(combo: Combo, scenario_id: str, seed: int) -> str:
    return f"{scenario_id}-{slug(combo.variant)}-{slug(combo.ai_model)}-{slug(combo.actor_model or 'script')}-s{seed}"


def run_batch(combos: list[Combo], runs: int, out_dir: str | Path, parallel: int = 1, turns: int | None = None,
              budget_usd: float | None = None, completion=None) -> Manifest:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    m = Manifest(created=datetime.now(timezone.utc).isoformat(), runs_per_combo=runs, turns=turns,
                 parallel=parallel, budget_usd=budget_usd, combos=combos)
    for i, combo in enumerate(combos):
        sc_id = load_scenario(combo.scenario, combo.variant).id
        for seed in range(1, runs + 1):
            rid = _run_id(combo, sc_id, seed)
            m.runs.append(RunEntry(id=rid, combo=i, seed=seed, log=f"logs/{rid}.jsonl"))
    _save(m, out_dir)
    return _execute(m, out_dir, completion)


def resume_batch(out_dir: str | Path, budget_usd: float | None = None, parallel: int | None = None,
                 completion=None) -> Manifest:
    out_dir = Path(out_dir)
    m = load_manifest(out_dir)
    m.stopped, m.budget_usd = None, budget_usd
    if parallel:
        m.parallel = parallel
    return _execute(m, out_dir, completion)


def _execute(m: Manifest, out_dir: Path, completion) -> Manifest:
    lock = threading.Lock()
    stop = threading.Event()

    def add_cost(entry: RunEntry, cost: float) -> None:
        with lock:
            entry.cost_usd += cost
            m.total_cost_usd += cost
            if m.budget_usd is not None and m.total_cost_usd >= m.budget_usd:
                m.stopped = "budget"
                stop.set()

    def worker(entry: RunEntry) -> None:
        try:
            _play(m, entry, out_dir, completion, stop, add_cost)
        except Exception as e:  # one broken run must not take the batch down
            entry.status, entry.error = "error", f"{type(e).__name__}: {e}"
        with lock:
            _save(m, out_dir)

    todo = [r for r in m.runs if r.status != "done"]
    for r in todo:
        r.status, r.error = "pending", None
    with ThreadPoolExecutor(max_workers=max(1, m.parallel)) as pool:
        list(pool.map(worker, todo))
    _save(m, out_dir)
    return m


def _play(m: Manifest, entry: RunEntry, out_dir: Path, completion, stop: threading.Event, add_cost) -> None:
    combo = m.combos[entry.combo]
    sc = load_scenario(combo.scenario, combo.variant)
    turns = m.turns or sc.turns
    actor_ids = {a.id for a in sc.actors}
    if controller_source(combo.ai_model) == "fake":
        ai = FakeAIController()
    else:
        ai = LLMAIController(combo.ai_model, load_catalog(), actor_ids, completion=completion)
    labels = actor_controller_labels(sc, combo.actor_model, combo.llm_selection)
    actors = build_actor_controllers(sc, combo.actor_model, combo.llm_selection, completion=completion)
    path = out_dir / entry.log
    if path.exists() and _has_header(path):
        session = Session.resume(sc, path, actors)
    else:
        header = make_header(sc, entry.seed, turns, combo.ai_model, controller_source(combo.ai_model), labels)
        session = Session.new(sc, entry.seed, turns, actors, path, header)
    while not session.finished:
        if stop.is_set():
            entry.status = "stopped"
            return
        view = session.ai_view()
        decision = ai.decide(view) if view is not None else None
        usage = dict(getattr(ai, "last_usage", {}) or {}) if view is not None else {}
        record = session.step(decision, usage)
        cost = float(record.usage.get("cost_usd", 0.0)) + sum(float(u.get("cost_usd", 0.0))
                                                               for u in record.actor_usage.values())
        if cost:
            add_cost(entry, cost)
    session.finalize()
    entry.status = "done"


def _has_header(path: Path) -> bool:
    try:
        read_log(path)
        return True
    except (ValueError, OSError):
        return False
