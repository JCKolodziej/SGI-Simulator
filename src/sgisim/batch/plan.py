"""What a batch runs: combinations of scenario (variant), AI model and actor model."""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel

from sgisim.scenario import expand_variants, with_size


class Combo(BaseModel, frozen=True):
    scenario: str
    variant: str = "default"
    ai_model: str
    actor_model: str | None = None
    llm_actors: str | None = None
    deeds_only: bool = False

    @property
    def llm_selection(self) -> str | None:
        """Which actors the actor model plays: explicit, or the default for the world size."""
        return self.llm_actors or ("auto" if self.actor_model else None)


def matrix(scenarios: list[str | Path], ai_models: list[str], actor_models: list[str | None] | None = None,
           variants: list[str] | None = None, llm_actors: str | None = None,
           sizes: list[str] | None = None, deeds_only: bool = False) -> list[Combo]:
    actor_models = actor_models or [None]
    combos = []
    for path in scenarios:
        names = [n for n, _ in expand_variants(path)]
        chosen = names if not variants else [v for v in variants if v in names]
        if variants and len(chosen) != len(variants):
            missing = [v for v in variants if v not in names]
            raise ValueError(f"{path}: unknown variant(s): {', '.join(missing)}")
        for variant in [with_size(v, s) for v in chosen for s in (sizes or [None])]:
            for model in ai_models:
                for actor_model in actor_models:
                    combos.append(Combo(scenario=str(path), variant=variant, ai_model=model, actor_model=actor_model,
                                        llm_actors=(llm_actors or "auto") if actor_model else None, deeds_only=deeds_only))
    return combos


def load_experiment(path: str | Path) -> tuple[list[Combo], dict]:
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    settings = {k: v for k, v in data.items() if k != "combos"}
    combos = []
    for c in data.get("combos") or []:
        scenario = Path(c["scenario"])
        if not scenario.is_absolute():
            scenario = path.parent / scenario
        combos.append(Combo(scenario=str(scenario), variant=with_size(c.get("variant", "default"), c.get("size")),
                            ai_model=c["model"],
                            actor_model=c.get("actor_model"), llm_actors=c.get("llm_actors"),
                            deeds_only=bool(c.get("deeds_only"))))
    return combos, settings
