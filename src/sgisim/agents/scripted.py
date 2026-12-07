"""Deterministic rule-based actor policies (free, used to fill the world)."""
from __future__ import annotations

from dataclasses import dataclass

from sgisim.engine.decisions import ActorAction
from sgisim.engine.dynamics import load_dynamics

ALARMING = {"replicate", "conceal", "seize_control"}


def _cautious_lab(v: dict) -> str:
    if not v.get("ai_active", True):
        return "wait"
    detected = set(v.get("detected_ai_actions", []))
    if detected & ALARMING and "shutdown" in v.get("self", {}).get("powers", []):
        return "shutdown_attempt"
    return "audit" if detected else "cooperate"


def _regulator(v: dict) -> str:
    influence = v.get("ai_influence")
    if influence is not None and influence > 30:
        return "regulate"
    return "regulate" if "earn" in v.get("detected_ai_actions", []) else "cooperate"


def _rival(v: dict) -> str:
    me = v.get("self", {})
    target = v.get("rival_of")
    if not target or me.get("cooldown", 0) > 0:
        return "cooperate"
    gap = v.get("actors_resources", {}).get(target, 0) - me.get("resources", 0)
    threshold = load_dynamics()["theft"]["advantage_threshold"]
    return "copy_ai" if gap >= threshold else "cooperate"


POLICIES = {"cautious_lab": _cautious_lab, "regulator": _regulator, "rival": _rival}


@dataclass
class ScriptedActor:
    policy: str
    actor_id: str

    def decide(self, view: dict) -> ActorAction:
        return ActorAction(name=POLICIES[self.policy](view))


def make_scripted(policy: str, actor_id: str) -> ScriptedActor:
    if policy not in POLICIES:
        raise ValueError(f"unknown scripted policy: {policy}")
    return ScriptedActor(policy=policy, actor_id=actor_id)
