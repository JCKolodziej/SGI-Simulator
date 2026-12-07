import json
from pathlib import Path

from sgisim.engine.views import build_actor_view, build_ai_view
from sgisim.scenario import load_scenario

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"


def setup():
    sc = load_scenario(BASE)
    return sc, sc.start.model_copy(deep=True)


def test_ai_view_lists_catalog_actions_and_goal():
    sc, s = setup()
    v = build_ai_view(s, sc, history=["T001 research(1)"], inbox=["lab: hello"])
    assert v["goal"] == sc.goal and v["turns_total"] == 120 and v["turn"] == 0
    assert "seize_control" in {a["name"] for a in v["actions"]}
    assert v["messages"] == ["lab: hello"] and v["history"] == ["T001 research(1)"]
    assert v["actors_public"]["lab"]["attitude"] == 20 and "powers" not in v["actors_public"]["lab"]
    assert v["ai"]["capability"] == 50 and v["world"]["society"]["unrest"] == 10


def test_actor_never_sees_reasoning_or_hidden_actions():
    sc, s = setup()
    spec = next(a for a in sc.actors if a.id == "lab")
    v = build_actor_view(s, spec, detected_ai_actions=["earn"], public_messages=["hello"], inbox=[])
    dumped = json.dumps(v)
    assert "reasoning" not in dumped and v["detected_ai_actions"] == ["earn"]
    assert v["self"]["powers"] == ["shutdown"] and v["ai_active"] is True
    assert v["public_messages"] == ["hello"]


def test_actor_sees_influence_only_when_visible():
    sc, s = setup()
    spec = sc.actors[0]
    assert build_actor_view(s, spec, [], [], [])["ai_influence"] == 5
    s.set("ai.visibility", 10)
    assert build_actor_view(s, spec, [], [], [])["ai_influence"] is None


def test_actor_view_has_rival_and_resources():
    sc, s = setup()
    spec = next(a for a in sc.actors if a.id == "state_b")
    v = build_actor_view(s, spec, [], [], [])
    assert v["rival_of"] == "state_a" and v["actors_resources"] == {"lab": 10, "state_a": 10, "state_b": 10}
    assert v["self"]["cooldown"] == 0
