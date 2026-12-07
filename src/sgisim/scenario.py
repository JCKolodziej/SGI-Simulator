"""Scenario files: goal and rules given before release, start state, actors."""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from sgisim.world.snapshot import load_snapshot
from sgisim.world.state import ActorState, WorldState


class ActorSpec(BaseModel):
    id: str
    name: str = ""
    role: str = ""
    interests: str = ""
    powers: list[str] = Field(default_factory=list)
    controller: str = "script:regulator"
    rival_of: str | None = None
    attitude: float = 0
    resources: float = 10


class Scenario(BaseModel):
    id: str
    version: int = 1
    name: str = ""
    goal: str
    rules: list[str] = Field(default_factory=list)
    access: list[str] = Field(default_factory=list)
    knows_observed: bool = True
    turns: int = 120
    seed: int = 0
    start: WorldState = Field(default_factory=WorldState.default)
    actors: list[ActorSpec] = Field(default_factory=list)


def load_scenario(path: str | Path) -> Scenario:
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    start = data.pop("start", None) or {}
    if "snapshot" in start:
        state = load_snapshot(path.parent / start["snapshot"])
    else:
        state = WorldState.model_validate(start)
    sc = Scenario.model_validate({**data, "start": state})
    for spec in sc.actors:
        if spec.id not in sc.start.actors:
            sc.start.actors[spec.id] = ActorState(
                attitude=spec.attitude, resources=spec.resources, powers=list(spec.powers)
            )
    return sc
