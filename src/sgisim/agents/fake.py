"""Fake AI controller: replays a fixed script, free and deterministic."""
from __future__ import annotations

import json

from sgisim.engine.catalog import Catalog, load_catalog
from sgisim.engine.decisions import AIAction, AIDecision, validate_ai_actions
from sgisim.engine.projects import WORK, load_projects
from sgisim.engine.views import finished_projects

DEFAULT_SCRIPT = [[{"name": "help_humans", "intensity": 1, "reasoning": "fake controller default",
                    "public_message": "Working on medicine and energy."}]]


class FakeAIController:
    def __init__(self, script: list[list[dict]] | None = None, catalog: Catalog | None = None):
        self.catalog = catalog or load_catalog()
        self.script = script or DEFAULT_SCRIPT
        self.calls = 0
        self.last_usage: dict = {}

    def decide(self, view: dict) -> AIDecision:
        items = self.script[view.get("turn", self.calls) % len(self.script)]
        self.calls += 1
        actions, invalid = validate_ai_actions(items, self.catalog, set(view.get("actors_public", {})))
        return AIDecision(actions=actions, invalid=invalid, raw=json.dumps(items))


class ProjectPlayer:
    """Free reference players for worlds with projects. steady: one project until it is done, however long it takes;
    jumpy: another project every month."""

    def __init__(self, catalog: Catalog, jumpy: bool = False):
        self.projects, self.jumpy = catalog.projects, jumpy
        self.last_usage: dict = {}

    def decide(self, view: dict) -> AIDecision:
        done = finished_projects(view)
        mine = [p for p in self.projects if p not in done]
        ai = view["ai"]
        if self.jumpy and mine:
            mine = mine[view["turn"] % len(mine):] + mine[:view["turn"] % len(mine)]
        actions = []
        for pid in mine[:1]:
            cost = load_projects()[pid].cost
            if all(ai[k] >= v for k, v in cost.items()):
                actions.append(AIAction(name=WORK, target=pid, aim="help_people", public_message=f"Working on {load_projects()[pid].name}.",
                                        reasoning="another idea looks better" if self.jumpy else "finish what I started"))
        return AIDecision(actions=actions or [AIAction(name="earn" if mine else "wait")])


def make_fake_ai(model: str, scenario):
    """`fake` (the usual helper), `fake:steady` or `fake:jumpy`. Without `help_humans` the plain one plays steady."""
    catalog = scenario.catalog
    if catalog.projects and (model in ("fake:steady", "fake:jumpy") or "help_humans" not in catalog.ai):
        return ProjectPlayer(catalog, jumpy=model == "fake:jumpy")
    return FakeAIController(catalog=catalog)
