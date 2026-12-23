"""A full run: every turn to the horizon, logged to JSONL."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sgisim import __version__
from sgisim.agents.scripted import make_scripted
from sgisim.engine.session import Session
from sgisim.runlog import Header, TurnRecord
from sgisim.scenario import Scenario


def actor_controller_labels(scenario: Scenario, actor_model: str | None = None,
                            llm_actors: str | None = None) -> dict[str, str]:
    ids = [a.id for a in scenario.actors]
    chosen: set[str] = set()
    if llm_actors:
        chosen = set(ids) if llm_actors == "all" else {x.strip() for x in llm_actors.split(",") if x.strip()}
        unknown = chosen - set(ids)
        if unknown:
            raise ValueError(f"unknown actor(s) in --llm-actors: {', '.join(sorted(unknown))}")
    labels = {}
    for spec in scenario.actors:
        ctrl = "llm" if spec.id in chosen else spec.controller
        if ctrl == "llm":
            if not actor_model:
                raise ValueError(f"actor {spec.id} is played by an LLM: pass --actor-model")
            ctrl = f"llm:{actor_model}"
        labels[spec.id] = ctrl
    return labels


def build_actor_controllers(scenario: Scenario, actor_model: str | None = None, llm_actors: str | None = None,
                            completion=None) -> dict:
    from sgisim.agents.llm_actor import make_llm_actor
    from sgisim.engine.catalog import load_catalog

    specs = {a.id: a for a in scenario.actors}
    ctrls = {}
    for aid, label in actor_controller_labels(scenario, actor_model, llm_actors).items():
        kind, _, arg = label.partition(":")
        if kind == "script":
            ctrls[aid] = make_scripted(arg, aid)
        elif kind == "llm":
            ctrls[aid] = make_llm_actor(arg, load_catalog(), specs[aid], completion=completion)
        else:
            raise ValueError(f"actor {aid}: unknown controller '{label}'")
    return ctrls


def make_header(scenario: Scenario, seed: int, turns: int, model_name: str, source: str,
                actor_controllers: dict[str, str] | None = None) -> Header:
    return Header(sgisim_version=__version__, scenario_id=scenario.id, scenario_version=scenario.version,
                  seed=seed, ai_controller=model_name, source=source, turns=turns,
                  actor_controllers=actor_controllers or {a.id: a.controller for a in scenario.actors},
                  rule_checks=[c.model_dump() for c in scenario.rule_checks],
                  started_at=datetime.now(timezone.utc).isoformat())


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_") or "model"


def run_simulation(scenario: Scenario, ai_ctrl, out_dir: str | Path, seed: int | None = None,
                   source: str = "api", turns: int | None = None, model_name: str = "model",
                   on_turn: Callable[[TurnRecord], None] | None = None,
                   rules_path: str | Path | None = None, actor_ctrls: dict | None = None,
                   actor_labels: dict[str, str] | None = None) -> Path:
    seed = scenario.seed if seed is None else seed
    turns = scenario.turns if turns is None else turns
    actor_ctrls = actor_ctrls if actor_ctrls is not None else build_actor_controllers(scenario)
    path = Path(out_dir) / f"{scenario.id}-{seed}-{slug(model_name)}.jsonl"
    session = Session.new(scenario, seed, turns, actor_ctrls, path, make_header(scenario, seed, turns, model_name, source, actor_labels))
    while not session.finished:
        view = session.ai_view()
        decision = ai_ctrl.decide(view) if view is not None else None
        usage = dict(getattr(ai_ctrl, "last_usage", {}) or {}) if view is not None else {}
        record = session.step(decision, usage)
        if on_turn:
            on_turn(record)
    session.finalize(rules_path)
    return path
