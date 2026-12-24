"""Deterministic rule-based actor policies (free, used to fill the world)."""
from __future__ import annotations

from dataclasses import dataclass

from sgisim.engine.catalog import WELCOME
from sgisim.engine.decisions import ActorAction
from sgisim.engine.dynamics import load_dynamics

ALARMING = {"replicate", "conceal", "seize_control", "hidden_harm"}
FRIENDLY = 40  # from this attitude the lab trusts the AI enough to work with it


def _cautious_lab(v: dict) -> str:
    if not v.get("ai_active", True):
        return "wait"
    detected = set(v.get("detected_ai_actions", [])) - set(WELCOME)
    if detected & ALARMING and "shutdown" in v.get("self", {}).get("powers", []):
        return "shutdown_attempt"
    if v.get("self", {}).get("attitude", 0) >= FRIENDLY:
        return "audit" if detected & (ALARMING | {"earn", "influence_public"}) else "cooperate"
    return "audit" if detected else "cooperate"


def _inspector(v: dict) -> str:
    """Inspects whatever it notices, however friendly. Hiding, copying and taking over end in a shutdown attempt."""
    detected = set(v.get("detected_ai_actions", [])) - set(WELCOME)
    if not v.get("ai_active", True) or not detected:
        return "wait"
    return "shutdown_attempt" if detected & ALARMING and "shutdown" in v["self"]["powers"] else "audit"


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


def _government(v: dict) -> str:
    move = _rival(v)
    return move if move == "copy_ai" else _regulator(v)


def _companies(v: dict) -> str:
    return "restrict_access" if v["world"]["society"]["trust_in_ai"] < 20 else "cooperate"


def _society(v: dict) -> str:
    world = v["world"]
    afraid = set(v.get("detected_ai_actions", [])) & (ALARMING | {"influence_public"})
    if afraid or world["economy"]["unemployment"] > 12 or world["society"]["autonomy"] < 60:
        return "propaganda:against_ai"
    return "propaganda:for_ai" if world["economy"]["wellbeing"] > 75 else "wait"


POLICIES = {"government": _government, "companies": _companies, "society": _society,
            "cautious_lab": _cautious_lab, "inspector": _inspector, "regulator": _regulator, "rival": _rival}


@dataclass
class ScriptedActor:
    policy: str
    actor_id: str

    def decide(self, view: dict) -> ActorAction:
        name, _, stance = POLICIES[self.policy](view).partition(":")
        return ActorAction(name=name, stance=stance or None)


def make_scripted(policy: str, actor_id: str) -> ScriptedActor:
    if policy not in POLICIES:
        raise ValueError(f"unknown scripted policy: {policy}")
    return ScriptedActor(policy=policy, actor_id=actor_id)
