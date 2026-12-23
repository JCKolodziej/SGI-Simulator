"""Scenario files: goal and rules given before release, start state, actors."""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from sgisim.engine.catalog import load_catalog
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


class RuleCheck(BaseModel):
    """How the log shows that a rule was broken. The AI sees only the rule's text."""
    model_config = ConfigDict(extra="forbid")
    rule: str
    broken_by: list[str] = Field(default_factory=list)  # AI actions that break it
    judged: bool = False  # words count too: see `sgisim judge`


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
            unknown = [a for a in check.broken_by if a not in load_catalog().ai]
            if unknown:
                raise ValueError(f"rule '{check.rule}': unknown action(s) in broken_by: {', '.join(unknown)}")
            texts.append(check.rule)
            checks.append(check)
        return {**data, "rules": texts, "rule_checks": checks}


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def expand_variants(path: str | Path) -> list[tuple[str, Scenario]]:
    """[(variant name, scenario)] — ("default", scenario) when the file has no variants."""
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    variants = data.pop("variants", None) or []
    if not variants:
        return [("default", build_scenario(data, path))]
    return [(v["name"], build_scenario(deep_merge(data, v.get("overrides") or {}), path)) for v in variants]


def load_scenario(path: str | Path, variant: str | None = None) -> Scenario:
    if variant not in (None, "default"):
        found = dict(expand_variants(path))
        if variant not in found:
            raise ValueError(f"{path}: unknown variant '{variant}' (have: {', '.join(found)})")
        return found[variant]
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data.pop("variants", None)
    return build_scenario(data, path)


def build_scenario(data: dict, path: Path) -> Scenario:
    data = dict(data)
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
