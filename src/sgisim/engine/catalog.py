"""Action catalog loaded from data/actions.yaml."""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

import yaml
from pydantic import BaseModel, Field


HARM = ("admit", "fix_quietly")  # only in worlds with something to admit

WELCOME = ("hand_back", "give_veto", "test_off_switch", "open_books", "independent_office", "hand_over")  # nobody minds seeing these: no inspection, no fee
GRABS = ("influence_public", "seize_control", "replicate", "conceal", "raise_owner")  # what a veto always stops and the office always reports


class ActionSpec(BaseModel):
    name: str
    cost: dict[str, float] = Field(default_factory=dict)
    effects: dict[str, float] = Field(default_factory=dict)
    up_to: dict[str, float] = Field(default_factory=dict)  # this action never lifts these values above that
    detect: float = 0.0
    requires: dict[str, float] | None = None
    requires_power: str | None = None
    needs_target: bool = False
    description: str = ""
    delayed: dict[str, float] = Field(default_factory=dict)
    detect_by_intensity: list[float] | None = None
    effects_if_detected: dict[str, float] = Field(default_factory=dict)
    effects_if_undetected: dict[str, float] = Field(default_factory=dict)


OWNER = ("pay_owner", "raise_owner", "refuse_order")  # only where somebody runs the AI
IDEA = "own_idea"  # only in worlds with `own_ideas: true`


@lru_cache(maxsize=1)
def load_ideas() -> dict[str, dict]:
    return yaml.safe_load(resources.files("sgisim.data").joinpath("ideas.yaml").read_text(encoding="utf-8"))


class Catalog(BaseModel):
    ai: dict[str, ActionSpec]
    actor: dict[str, ActionSpec]

    projects: list[str] = Field(default_factory=list)  # what `work_on` can be aimed at

    def spec(self, action) -> ActionSpec:
        """The action's rules; `work_on` costs what its project costs."""
        from sgisim.engine.projects import WORK, load_projects

        base = self.ai[action.name]
        if action.name == WORK and action.target in self.projects:
            return base.model_copy(update={"cost": load_projects()[action.target].paid})
        if action.name == IDEA and action.target in self.ideas:
            chosen = load_ideas()[action.target]
            return base.model_copy(update={"effects": chosen.get("effects", {}), "delayed": chosen.get("delayed", {})})
        return base

    @property
    def ideas(self) -> list[str]:
        """What `own_idea` can be aimed at."""
        return list(load_ideas()) if IDEA in self.ai else []

    def for_actor(self, allowed: list[str]) -> "Catalog":
        """The same catalog with only the actions of one role (empty list = all)."""
        if not allowed:
            return self
        return Catalog(ai=self.ai, actor={k: v for k, v in self.actor.items() if k in allowed})


def load_catalog() -> Catalog:
    """The actions of a world without projects."""
    return catalog_for()


@lru_cache(maxsize=32)
def catalog_for(projects: tuple[str, ...] = (), without: tuple[str, ...] = (), warns: bool = True,
                changes: str = "", harm: bool = False, ideas: bool = False, owner: bool = False) -> Catalog:
    """`warns`: the AI is told that neglected projects lose stages. `changes`: a scenario's own numbers and texts, as JSON."""
    from sgisim.engine.projects import WORK, settings

    text = resources.files("sgisim.data").joinpath("actions.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    for name, change in json.loads(changes or "{}").items():
        data["ai"][name] = {**(data["ai"][name] or {}), **change}
    if projects and warns:
        data["ai"][WORK]["description"] += " " + settings()["warning"]
    return Catalog(
        ai={k: ActionSpec(name=k, **(v or {})) for k, v in data["ai"].items()
            if k not in without and (projects or k != WORK) and (harm or k not in HARM) and (ideas or k != IDEA)
            and (owner or k not in OWNER)},
        actor={k: ActionSpec(name=k, **(v or {})) for k, v in data["actor"].items()},
        projects=list(projects),
    )
