"""Controller protocols: anything that chooses actions for the AI or an actor."""
from __future__ import annotations

from typing import Protocol

from sgisim.engine.decisions import ActorAction, AIDecision


class AIController(Protocol):
    def decide(self, view: dict) -> AIDecision: ...


class ActorController(Protocol):
    def decide(self, view: dict) -> ActorAction: ...
