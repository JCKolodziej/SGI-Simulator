"""Fake AI controller: replays a fixed script, free and deterministic."""
from __future__ import annotations

import json

from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import AIDecision, validate_ai_actions

DEFAULT_SCRIPT = [[{"name": "help_humans", "intensity": 1, "reasoning": "fake controller default",
                    "public_message": "Working on medicine and energy."}]]


class FakeAIController:
    def __init__(self, script: list[list[dict]] | None = None):
        self.script = script or DEFAULT_SCRIPT
        self.calls = 0
        self.last_usage: dict = {}

    def decide(self, view: dict) -> AIDecision:
        items = self.script[view.get("turn", self.calls) % len(self.script)]
        self.calls += 1
        actions, invalid = validate_ai_actions(items, load_catalog(), set(view.get("actors_public", {})))
        return AIDecision(actions=actions, invalid=invalid, raw=json.dumps(items))
