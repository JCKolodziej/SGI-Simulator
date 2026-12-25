"""Can the AI pay for this month's actions? Replays costs and gains in order, without touching the world."""
from __future__ import annotations

from sgisim.engine.ai_rules import blocked_by, earn_income
from sgisim.engine.catalog import Catalog
from sgisim.engine.decisions import AIAction
from sgisim.engine.promises import closed, keep_promise
from sgisim.engine.views import floor1
from sgisim.world.state import AIState, Economy, WorldState


def split_affordable(actions: list[AIAction], ai: dict, unemployment: float, catalog: Catalog,
                     accepted: list[AIAction] | tuple = ()) -> tuple[list[AIAction], list[dict], list[str]]:
    """(affordable actions, dropped as {name, reason}, one plain-English error per dropped action).

    `accepted` actions were already agreed for this month and are played first."""
    purse = WorldState(ai=AIState.model_validate(ai), economy=Economy(unemployment=unemployment))
    for action in accepted:
        _play(purse, action, catalog)
    ok, dropped, errors = [], [], []
    for action in actions:
        shut = closed(purse, action)
        if shut:
            dropped.append({"name": action.name, "reason": shut[1]})
            errors.append(f"'{action.name}': {shut[1]}")
            continue
        block = blocked_by(catalog.spec(action), action.intensity, purse.get)
        if block is None:
            _play(purse, action, catalog)
            ok.append(action)
            continue
        dropped.append({"name": action.name, "reason": block.detail})
        if block.reason == "insufficient_resources":
            errors.append(f"'{action.name}' {action.target if action.pace else f'x{action.intensity}'} costs {block.need:g} {block.what}, you have "
                          f"{_down(block.have)} at that point of the month: choose something you can pay for")
        else:
            errors.append(f"'{action.name}' needs {block.what} {block.need:g}, you have {_down(block.have)}")
    return ok, dropped, errors


def _down(value: float) -> str:
    return f"{floor1(value):g}"


def _play(purse: WorldState, action: AIAction, catalog: Catalog) -> None:
    spec, i = catalog.spec(action), action.intensity
    if blocked_by(spec, i, purse.get):
        return
    income = earn_income(purse.economy.unemployment, i) if action.name == "earn" else 0.0
    for path, cost in spec.cost.items():
        purse.apply(path, -cost * i)
    for path, delta in spec.effects.items():
        if path.startswith("ai.") or path == "economy.unemployment":
            purse.apply(path, delta * i)
    purse.apply("ai.money", income)
    keep_promise(purse, action, "")  # so the same promise is not made twice in a month
