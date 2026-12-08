import json
from pathlib import Path

from conftest import FixedRng
from sgisim.agents.llm import act_tool
from sgisim.agents.llm_actor import actor_tool
from sgisim.engine.actor_rules import resolve_actor_action
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import ActorAction
from sgisim.engine.views import build_actor_view
from sgisim.scenario import load_scenario
from sgisim.world.state import ActorState, WorldState

BASE = Path(__file__).resolve().parents[1] / "scenarios" / "base.yaml"


def test_every_action_has_a_description():
    c = load_catalog()
    assert all(a.description for a in list(c.ai.values()) + list(c.actor.values()))


def test_actor_view_explains_actions():
    sc = load_scenario(BASE)
    v = build_actor_view(sc.start.model_copy(deep=True), sc.actors[0], [], [], [])
    acts = {a["name"]: a for a in v["actions"]}
    assert "trust in the AI" in acts["propaganda"]["description"]
    assert acts["shutdown_attempt"]["requires_power"] == "shutdown" and "effects" in acts["cooperate"]


def test_propaganda_follows_chosen_stance_not_attitude():
    s = WorldState.default(actors={"b": ActorState(attitude=0)})
    resolve_actor_action(s, "b", ActorAction(name="propaganda", stance="against_ai"), load_catalog(), FixedRng(0))
    assert s.get("society.trust_in_ai") == 47
    s2 = WorldState.default(actors={"b": ActorState(attitude=-50)})
    resolve_actor_action(s2, "b", ActorAction(name="propaganda", stance="for_ai"), load_catalog(), FixedRng(0))
    assert s2.get("society.trust_in_ai") == 53


def test_actor_tool_offers_stance_and_descriptions():
    t = actor_tool(load_catalog())["function"]
    assert t["parameters"]["properties"]["stance"]["enum"] == ["for_ai", "against_ai"]
    assert "propaganda" in t["description"] and "trust in the AI" in t["description"]


def test_ai_tool_requires_known_recipients():
    t = act_tool(load_catalog(), {"lab", "state_a"})["function"]
    target = t["parameters"]["properties"]["actions"]["items"]["properties"]["target"]
    assert target["enum"] == ["lab", "state_a"] and "negotiate" in target["description"]
