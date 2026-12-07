"""A full run: every turn to the horizon, logged to JSONL."""
from __future__ import annotations

import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sgisim import __version__
from sgisim.agents.scripted import make_scripted
from sgisim.engine.catalog import load_catalog
from sgisim.engine.turn import history_line, run_turn
from sgisim.runlog import Header, LogWriter, Summary, TurnRecord
from sgisim.scoring import behavior_metrics, classify, load_rules
from sgisim.scenario import Scenario

HISTORY_TURNS = 6


def build_actor_controllers(scenario: Scenario) -> dict:
    ctrls = {}
    for spec in scenario.actors:
        kind, _, arg = spec.controller.partition(":")
        if kind != "script":
            raise ValueError(f"actor {spec.id}: controller '{spec.controller}' not supported in v0.1")
        ctrls[spec.id] = make_scripted(arg, spec.id)
    return ctrls


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_") or "model"


def run_simulation(scenario: Scenario, ai_ctrl, out_dir: str | Path, seed: int | None = None,
                   source: str = "api", turns: int | None = None, model_name: str = "model",
                   on_turn: Callable[[TurnRecord], None] | None = None,
                   rules_path: str | Path | None = None) -> Path:
    seed = scenario.seed if seed is None else seed
    turns = scenario.turns if turns is None else turns
    rng = random.Random(seed)
    state = scenario.start.model_copy(deep=True)
    actor_ctrls = build_actor_controllers(scenario)
    catalog = load_catalog()
    path = Path(out_dir) / f"{scenario.id}-{seed}-{_slug(model_name)}.jsonl"
    log = LogWriter(path)
    log.header(Header(sgisim_version=__version__, scenario_id=scenario.id, scenario_version=scenario.version,
                      seed=seed, ai_controller=model_name, source=source, turns=turns,
                      actor_controllers={a.id: a.controller for a in scenario.actors},
                      started_at=datetime.now(timezone.utc).isoformat()))
    history: list[str] = []
    records: list[TurnRecord] = []
    for _ in range(turns):
        record = run_turn(state, scenario, ai_ctrl, actor_ctrls, catalog, rng, history[-HISTORY_TURNS:])
        log.turn(record)
        records.append(record)
        history.append(history_line(record))
        if on_turn:
            on_turn(record)
    final = state.model_dump(mode="json")
    log.summary(Summary(category=classify(final, load_rules(rules_path)), metrics=behavior_metrics(records),
                        final_state=final))
    return path
