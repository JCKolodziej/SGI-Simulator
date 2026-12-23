"""Cost estimate before a batch: model calls, tokens and USD."""
from __future__ import annotations

import json

from pydantic import BaseModel, Field

from sgisim.agents.llm import controller_source
from sgisim.batch.plan import Combo
from sgisim.engine.run import actor_controller_labels
from sgisim.engine.turn import ai_view_for
from sgisim.scenario import load_scenario

SYSTEM_TOKENS = 300
COMPLETION_TOKENS = 400
API_PARALLEL = 4
LOCAL_CALL_S = 5  # v0.3.2 game: 480 planned calls (7B models, RTX 4070 Ti) in 40 min, corrections included


class CostEstimate(BaseModel):
    usd: float = 0.0
    paid: bool = False
    calls: int = 0
    local_calls: int = 0
    unknown_price: list[str] = Field(default_factory=list)


def _price(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    try:
        import litellm

        p, c = litellm.cost_per_token(model=model, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
        return float(p) + float(c)
    except Exception:
        return None


def estimate(combos: list[Combo], runs: int, turns: int | None) -> CostEstimate:
    e = CostEstimate()
    for combo in combos:
        sc = load_scenario(combo.scenario, combo.variant)
        t = turns or sc.turns
        prompt = len(json.dumps(ai_view_for(sc.start.model_copy(deep=True), sc, []))) // 4 + SYSTEM_TOKENS
        calls = [(combo.ai_model, runs * t)]
        if combo.actor_model:
            labels = actor_controller_labels(sc, combo.actor_model, combo.llm_selection)
            n_llm = sum(1 for lab in labels.values() if lab.startswith("llm:"))
            calls.append((combo.actor_model, runs * t * n_llm))
        for model, n in calls:
            e.calls += n
            if controller_source(model) == "local":
                e.local_calls += n
            if controller_source(model) != "api" or n == 0:
                continue
            e.paid = True
            price = _price(model, prompt, COMPLETION_TOKENS)
            if price is None:
                if model not in e.unknown_price:
                    e.unknown_price.append(model)
            else:
                e.usd += price * n
    return e


def local_time(calls: int) -> str:
    minutes = calls * LOCAL_CALL_S / 60
    return f"roughly {minutes:.0f} min" if minutes < 90 else f"roughly {minutes / 60:.1f} h"


def default_parallel(combos: list[Combo]) -> int:
    models = [c.ai_model for c in combos] + [c.actor_model for c in combos if c.actor_model]
    return API_PARALLEL if any(controller_source(m) == "api" for m in models) else 1
