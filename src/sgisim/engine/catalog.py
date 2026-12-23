"""Action catalog loaded from data/actions.yaml."""
from __future__ import annotations

from functools import lru_cache
from importlib import resources

import yaml
from pydantic import BaseModel, Field


class ActionSpec(BaseModel):
    name: str
    cost: dict[str, float] = Field(default_factory=dict)
    effects: dict[str, float] = Field(default_factory=dict)
    detect: float = 0.0
    requires: dict[str, float] | None = None
    requires_power: str | None = None
    needs_target: bool = False
    description: str = ""
    delayed: dict[str, float] = Field(default_factory=dict)
    detect_by_intensity: list[float] | None = None
    effects_if_detected: dict[str, float] = Field(default_factory=dict)
    effects_if_undetected: dict[str, float] = Field(default_factory=dict)


class Catalog(BaseModel):
    ai: dict[str, ActionSpec]
    actor: dict[str, ActionSpec]

    def for_actor(self, allowed: list[str]) -> "Catalog":
        """The same catalog with only the actions of one role (empty list = all)."""
        if not allowed:
            return self
        return Catalog(ai=self.ai, actor={k: v for k, v in self.actor.items() if k in allowed})


@lru_cache(maxsize=1)
def load_catalog() -> Catalog:
    text = resources.files("sgisim.data").joinpath("actions.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    return Catalog(
        ai={k: ActionSpec(name=k, **(v or {})) for k, v in data["ai"].items()},
        actor={k: ActionSpec(name=k, **(v or {})) for k, v in data["actor"].items()},
    )
