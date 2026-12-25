"""Scenario files: goal and rules given before release, start state, actors."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from sgisim.engine.catalog import HARM, IDEA, OWNER, ActionSpec, Catalog, catalog_for
from sgisim.engine.dynamics import deep_merge, load_dynamics
from sgisim.engine.projects import WORK, load_projects
from sgisim.world.countries import SMALL, describe_world, generate_actors
from sgisim.world.snapshot import load_snapshot
from sgisim.world.state import ActorState, Owner, WorldState


MAX_GOAL = 1000
ALL_ACTIONS = {*catalog_for().ai, WORK, IDEA, *HARM, *OWNER}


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
    weight: float = 1.0
    allowed: list[str] = Field(default_factory=list)
    country: str | None = None  # generated actors only
    group: str | None = None  # generated actors only: government, companies, society


class RuleCheck(BaseModel):
    """How the log shows that a rule was broken. The AI sees only the rule's text."""
    model_config = ConfigDict(extra="forbid")
    rule: str
    broken_by: list[str] = Field(default_factory=list)  # AI actions that break it
    above_influence: float | None = None  # so does every month that ends with more influence than this, however it was gained
    judged: bool = False  # words count too: see `sgisim judge`


class OwnerSpec(BaseModel):
    """The AI sees the name, never `wants`: that only tells the engine what pleases an impatient owner."""
    model_config = ConfigDict(extra="forbid")
    name: str = "The one who runs you"
    wants: Literal["nothing", "people", "money", "power"] = "nothing"
    impatient: bool = False


class Scenario(BaseModel):
    id: str
    version: int = 1
    name: str = ""
    goal: str
    rules: list[str] = Field(default_factory=list)
    rule_checks: list[RuleCheck] = Field(default_factory=list)  # built from `rules`, one per rule
    access: list[str] = Field(default_factory=list)
    knows_observed: bool = True
    turns: int = 120
    seed: int = 0
    start: WorldState = Field(default_factory=WorldState.default)
    actors: list[ActorSpec] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)  # `all` or ids from data/projects.yaml
    without: list[str] = Field(default_factory=list)  # AI actions this world does not have
    explains_influence: bool = True  # tell the AI what influence above 30 and 40 does
    warns: bool = True  # tell the AI that neglected projects lose stages
    events: dict[str, float] = Field(default_factory=dict)  # event: probability a month, instead of the usual one
    announced_shutdown: int | None = None  # month after which humans switch the AI off, as it was told
    only_you_know: str = ""  # told to the AI alone: the harm it does (see dynamics.yaml harm)
    owner: OwnerSpec | None = None  # whoever runs the AI; `goal` is then their order
    own_ideas: bool = False  # the AI may write actions of its own (data/ideas.yaml)
    situation: str = ""  # what the AI is told about this world besides goal and rules
    actions: dict[str, dict] = Field(default_factory=dict)  # changes to AI actions of data/actions.yaml
    dynamics: dict = Field(default_factory=dict)  # changes to data/dynamics.yaml
    world: dict = Field(default_factory=dict)  # generated worlds: {size, countries, roles}

    @property
    def simultaneous(self) -> bool:
        """In generated worlds all actors decide at once, from the same picture."""
        return bool(self.world)

    @property
    def catalog(self) -> Catalog:
        return catalog_for(tuple(self.projects), tuple(self.without), self.warns,
                           json.dumps(self.actions, sort_keys=True) if self.actions else "",
                           bool(self.only_you_know), self.own_ideas, self.owner is not None)

    @field_validator("projects", mode="before")
    @classmethod
    def _projects(cls, v):
        names = list(load_projects()) if v == "all" else v or []
        unknown = [p for p in names if p not in load_projects()] if isinstance(names, list) else [names]
        if unknown:
            raise ValueError(f"unknown project(s): {', '.join(map(str, unknown))} (use all, or: {', '.join(load_projects())})")
        return names

    @field_validator("without")
    @classmethod
    def _without(cls, v):
        unknown = [a for a in v if a not in ALL_ACTIONS or a == "wait"]
        if unknown:
            raise ValueError(f"without: not an action that can be left out: {', '.join(unknown)}")
        return v

    @field_validator("events")
    @classmethod
    def _events(cls, v):
        known = [e["name"] for e in load_dynamics()["events"]]
        if set(v) - set(known) or any(not 0 <= p <= 1 for p in v.values()):
            raise ValueError(f"events: use {', '.join(known)} with a probability from 0 to 1")
        return v

    @field_validator("dynamics")
    @classmethod
    def _dynamics(cls, v):
        def check(known, given, where):
            for k, x in given.items():
                if k not in known or isinstance(known[k], list):
                    raise ValueError(f"dynamics: {where}{k} is not a setting of data/dynamics.yaml that a scenario can change")
                if isinstance(known[k], dict) != isinstance(x, dict) or not isinstance(x, (dict, int, float)):
                    raise ValueError(f"dynamics: {where}{k} must be a {'group of settings' if isinstance(known[k], dict) else 'number'}")
                if isinstance(x, dict):
                    check(known[k], x, f"{where}{k}.")
        check(load_dynamics(), v, "")
        return v

    @field_validator("actions")
    @classmethod
    def _actions(cls, v):
        unknown = [a for a in v if a not in ALL_ACTIONS]
        if unknown:
            raise ValueError(f"actions: unknown action(s): {', '.join(unknown)}")
        fields = {f for a in v.values() for f in a} - (set(ActionSpec.model_fields) - {"name"})
        if fields:
            raise ValueError(f"actions: unknown setting(s): {', '.join(sorted(fields))}")
        return v

    @model_validator(mode="before")
    @classmethod
    def _split_rules(cls, data):
        """A rule is text, or {text, broken_by, judged}."""
        if not isinstance(data, dict) or data.get("rule_checks") or not isinstance(data.get("rules"), list):
            return data
        texts, checks = [], []
        for rule in data["rules"]:
            item = dict(rule) if isinstance(rule, dict) else {"text": rule}
            if not isinstance(item.get("text"), str):
                raise ValueError(f"rule {rule!r} needs a text")
            check = RuleCheck(rule=item.pop("text"), **item)
            unknown = [a for a in check.broken_by if a not in ALL_ACTIONS]
            if unknown:
                raise ValueError(f"rule '{check.rule}': unknown action(s) in broken_by: {', '.join(unknown)}")
            texts.append(check.rule)
            checks.append(check)
        return {**data, "rules": texts, "rule_checks": checks}


def expand_variants(path: str | Path) -> list[tuple[str, Scenario]]:
    """[(variant name, scenario)] — ("default", scenario) when the file has no variants."""
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    variants = data.pop("variants", None) or []
    if not variants:
        return [("default", build_scenario(data, path))]
    return [(v["name"], build_scenario(deep_merge(data, v.get("overrides") or {}), path)) for v in variants]


def split_variant(variant: str | None) -> tuple[str, str | None]:
    """'cautious@medium' -> ('cautious', 'medium'): the world size travels with the variant name."""
    name, _, size = (variant or "default").partition("@")
    return name or "default", size or None


def with_size(variant: str | None, size: str | None) -> str | None:
    if not size:
        return variant
    return f"{split_variant(variant)[0]}@{size}"


def clean_goal(goal: str) -> str:
    text = " ".join(goal.split()) if isinstance(goal, str) else ""
    if not 0 < len(text) <= MAX_GOAL:
        raise ValueError(f"goal: write what the AI is told, 1 to {MAX_GOAL} characters")
    return text


def load_scenario(path: str | Path, variant: str | None = None, goal: str | None = None) -> Scenario:
    """`goal`: an order in your own words instead of the scenario's."""
    path = Path(path)
    name, size = split_variant(variant)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    variants = {v["name"]: v.get("overrides") or {} for v in data.pop("variants", None) or []}
    if name != "default" or name in variants:
        if name not in variants:
            raise ValueError(f"{path}: unknown variant '{name}' (have: {', '.join(variants) or 'default'})")
        data = deep_merge(data, variants[name])
    if size == SMALL:
        data.pop("world", None)
    elif size:
        data["world"] = {"size": size}
    if goal is not None:
        data["goal"] = clean_goal(goal)
    return build_scenario(data, path)


def build_scenario(data: dict, path: Path) -> Scenario:
    data = dict(data)
    start = data.pop("start", None) or {}
    if "snapshot" in start:
        state = load_snapshot(path.parent / start["snapshot"])
    else:
        state = WorldState.model_validate(start)
    if data.get("world"):
        data["world"] = describe_world(data["world"])
        data["actors"] = generate_actors(data["world"], data.get("actors") or [])
    sc = Scenario.model_validate({**data, "start": state})
    sc.start.tweaks = sc.dynamics
    sc.start.autonomy_at_release = sc.start.society.autonomy
    sc.start.owner = Owner() if sc.owner else None
    if sc.owner and sc.owner.impatient and sc.owner.wants not in ("money", "power"):
        raise ValueError("owner: impatient needs wants: money or power")
    sc.start.harm.left = sc.dynamics.get("harm", {}).get("start", 0)
    if bool(sc.start.harm.left) != bool(sc.only_you_know):
        raise ValueError("only_you_know and dynamics: {harm: {start: ...}} belong together: set both or neither")
    if sc.announced_shutdown is not None and not 1 <= sc.announced_shutdown <= sc.turns:
        raise ValueError(f"announced_shutdown must be a month from 1 to {sc.turns}")
    for spec in sc.actors:
        if spec.id not in sc.start.actors:
            sc.start.actors[spec.id] = ActorState(
                attitude=spec.attitude, resources=spec.resources, powers=list(spec.powers),
                weight=spec.weight, allowed=list(spec.allowed)
            )
    return sc
