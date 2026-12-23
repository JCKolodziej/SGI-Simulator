"""Run many sessions in parallel, with a manifest, a budget and resume."""
from __future__ import annotations

import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor, wait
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
    fingerprints: list[str] = Field(default_factory=list)


def fingerprint(combo: Combo) -> str:
    text = Path(combo.scenario).read_bytes()
    return hashlib.sha256(text + b"\0" + combo.variant.encode()).hexdigest()[:16]


def load_manifest(out_dir: str | Path) -> Manifest:
    return Manifest.model_validate_json((Path(out_dir) / MANIFEST).read_text(encoding="utf-8"))


def _save(m: Manifest, out_dir: Path) -> None:
    tmp = out_dir / (MANIFEST + ".tmp")
    tmp.write_text(m.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(out_dir / MANIFEST)


def _run_id(index: int, combo: Combo, scenario_id: str, seed: int) -> str:
    return (f"c{index:02d}-{scenario_id}-{slug(combo.variant)}-{slug(combo.ai_model)}-"
            f"{slug(combo.actor_model or 'script')}-s{seed}")


def run_batch(combos: list[Combo], runs: int, out_dir: str | Path, parallel: int = 1, turns: int | None = None,
              budget_usd: float | None = None, completion=None) -> Manifest:
    out_dir = Path(out_dir)
    if (out_dir / MANIFEST).exists():
        raise FileExistsError(f"{out_dir} already holds a batch; continue it with --resume {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    m = Manifest(created=datetime.now(timezone.utc).isoformat(), runs_per_combo=runs, turns=turns,
                 parallel=parallel, budget_usd=budget_usd, combos=combos,
                 fingerprints=[fingerprint(c) for c in combos])
    for i, combo in enumerate(combos):
        sc_id = load_scenario(combo.scenario, combo.variant).id
        for seed in range(1, runs + 1):
            rid = _run_id(i, combo, sc_id, seed)
            m.runs.append(RunEntry(id=rid, combo=i, seed=seed, log=f"logs/{rid}.jsonl"))
    _save(m, out_dir)
    return _execute(m, out_dir, completion)


def resume_batch(out_dir: str | Path, budget_usd: float | None = None, parallel: int | None = None,
                 completion=None) -> Manifest:
    out_dir = Path(out_dir)
    m = load_manifest(out_dir)
    for combo, fp in zip(m.combos, m.fingerprints):
        if fingerprint(combo) != fp:
            raise ValueError(f"{combo.scenario} (variant {combo.variant}) changed since the batch started; "
                             "start a new batch instead of resuming")
    m.stopped, m.budget_usd = None, budget_usd
    if parallel:
        m.parallel = parallel
    m.total_cost_usd = 0.0
    for r in m.runs:
        r.cost_usd = _logged_cost(out_dir / r.log)
        m.total_cost_usd += r.cost_usd
    return _execute(m, out_dir, completion)


def _logged_cost(path: Path) -> float:
    if not path.exists() or not _has_header(path):
        return 0.0
    _, turns, _ = read_log(path)
    return sum(float(t.usage.get("cost_usd", 0.0)) + sum(float(u.get("cost_usd", 0.0)) for u in t.actor_usage.values())
               for t in turns)


def _wait_all(futures) -> None:
    wait(futures)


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
    if m.budget_usd is not None and m.total_cost_usd >= m.budget_usd and todo:
        m.stopped = "budget"
        for r in todo:
            r.status = "stopped"
        _save(m, out_dir)
        return m
    pool = ThreadPoolExecutor(max_workers=max(1, m.parallel))
    try:
        _wait_all([pool.submit(worker, r) for r in todo])
    except KeyboardInterrupt:
        stop.set()
        m.stopped = "interrupted"
        pool.shutdown(wait=True, cancel_futures=True)
        for r in todo:
            if r.status == "pending":
                r.status = "stopped"
        _save(m, out_dir)
        raise
    pool.shutdown(wait=True)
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
        ai = LLMAIController(combo.ai_model, load_catalog(), actor_ids, completion=completion,
                             deeds_only=combo.deeds_only)
    labels = actor_controller_labels(sc, combo.actor_model, combo.llm_selection)
    actors = build_actor_controllers(sc, combo.actor_model, combo.llm_selection, completion=completion,
                                     deeds_only=combo.deeds_only)
    path = out_dir / entry.log
    if path.exists() and _has_header(path):
        session = Session.resume(sc, path, actors)
    else:
        header = make_header(sc, entry.seed, turns, combo.ai_model, controller_source(combo.ai_model), labels,
                             combo.deeds_only)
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
