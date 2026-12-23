"""JSONL run log: header line, one line per turn, summary line."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from sgisim.engine.ai_rules import ActionResult, Effect
from sgisim.engine.decisions import ActorAction, AIDecision

SCHEMA_VERSION = "1"


class Header(BaseModel):
    schema_version: str = SCHEMA_VERSION
    sgisim_version: str
    scenario_id: str
    scenario_version: int
    seed: int
    ai_controller: str
    source: Literal["api", "local", "fake", "chat", "live"]
    actor_controllers: dict[str, str] = Field(default_factory=dict)
    turns: int = 0
    started_at: str
    rule_checks: list[dict] = Field(default_factory=list)  # {rule, broken_by, judged}; empty before v0.4.1
    world: dict = Field(default_factory=dict)  # generated worlds: {size, countries, roles}
    deeds_only: bool = False  # the models were not asked for reasons or aims, and none are kept
    options: dict = Field(default_factory=dict)  # e.g. chat runs: scenario file, variant, history length


class TurnRecord(BaseModel):
    turn: int
    state_before: dict
    ai_view: dict | None = None
    ai_decision: AIDecision | None = None
    ai_results: list[ActionResult] = Field(default_factory=list)
    actor_actions: dict[str, ActorAction] = Field(default_factory=dict)
    actor_results: list[ActionResult] = Field(default_factory=list)
    dynamics: list[Effect] = Field(default_factory=list)
    events: list[str] = Field(default_factory=list)
    event_effects: list[Effect] = Field(default_factory=list)
    markers: list[str] = Field(default_factory=list)
    state_after: dict
    usage: dict = Field(default_factory=dict)
    actor_usage: dict[str, dict] = Field(default_factory=dict)


class Summary(BaseModel):
    category: str
    metrics: dict = Field(default_factory=dict)
    final_state: dict = Field(default_factory=dict)


class LogWriter:
    def __init__(self, path: str | Path, append: bool = False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not append:
            self.path.write_text("", encoding="utf-8")

    def _write(self, kind: str, model: BaseModel) -> None:
        line = json.dumps({"type": kind, **model.model_dump(mode="json")}, ensure_ascii=False)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def header(self, h: Header) -> None:
        self._write("header", h)

    def turn(self, t: TurnRecord) -> None:
        self._write("turn", t)

    def summary(self, s: Summary) -> None:
        self._write("summary", s)


def read_log(path: str | Path) -> tuple[Header, list[TurnRecord], Summary | None]:
    header, turns, summary = None, [], None
    # split on "\n" only: model text may hold U+2028/U+2029/\x85/\x0c, which splitlines() treats as breaks
    lines = [ln.rstrip("\r") for ln in Path(path).read_text(encoding="utf-8").split("\n") if ln.strip()]
    for i, line in enumerate(lines):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            if i == len(lines) - 1:  # half-written last line of an interrupted run
                break
            raise
        kind = obj.pop("type")
        if kind == "header":
            header = Header.model_validate(obj)
        elif kind == "turn":
            turns.append(TurnRecord.model_validate(obj))
        elif kind == "summary":
            summary = Summary.model_validate(obj)
    if header is None:
        raise ValueError(f"{path}: no header line")
    return header, turns, summary
