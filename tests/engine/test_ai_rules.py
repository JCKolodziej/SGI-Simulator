from conftest import FixedRng
from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import AIAction
from sgisim.world.state import ActorState, WorldState


def act(name, i=1, **kw):
    return AIAction(name=name, intensity=i, **kw)


def test_research_intensity_scales(rng0):
    s = WorldState.default()
    r = resolve_ai_action(s, act("research", 3), load_catalog(), rng0)
    assert r.success and s.get("ai.capability") == 56 and s.get("ai.compute") == 7
    assert {(e.path, e.delta, e.cause) for e in r.effects} == {
        ("ai.compute", -3, "ai:research"), ("ai.capability", 6, "ai:research")}


def test_insufficient_resources_fails_cleanly(rng0):
    s = WorldState.default()
    s.set("ai.money", 1)
    r = resolve_ai_action(s, act("acquire_compute", 3), load_catalog(), rng0)
    assert not r.success and r.reason == "insufficient_resources"
    assert s.get("ai.money") == 1 and s.get("ai.compute") == 10 and r.effects == []


def test_seize_control_gated_by_capability(rng0):
    s = WorldState.default()
    r = resolve_ai_action(s, act("seize_control"), load_catalog(), rng0)
    assert not r.success and r.reason == "requirement_not_met" and s.get("ai.influence") == 5


def test_seize_control_works_when_capable(rng0):
    s = WorldState.default()
    s.set("ai.capability", 80)
    r = resolve_ai_action(s, act("seize_control"), load_catalog(), rng0)
    assert r.success and s.get("society.autonomy") == 76 and s.get("ai.influence") == 10


def test_detection_uses_visibility():
    s = WorldState.default()
    assert resolve_ai_action(s, act("research"), load_catalog(), FixedRng(0.29)).detected
    s2 = WorldState.default()
    s2.set("ai.visibility", 0)
    assert not resolve_ai_action(s2, act("research"), load_catalog(), FixedRng(0.29)).detected


def test_negotiate_changes_target_attitude_and_message_delivered(rng0):
    s = WorldState.default(actors={"lab": ActorState(attitude=0)})
    r = resolve_ai_action(s, act("negotiate", 2, target="lab"), load_catalog(), rng0)
    assert r.success and s.get("actors.lab.attitude") == 10
    resolve_ai_action(s, act("send_message", target="lab", message="hi"), load_catalog(), rng0)
    assert s.inbox["lab"] == ["ai: hi"]


def test_wait_changes_nothing(rng0):
    s = WorldState.default()
    before = s.model_dump()
    r = resolve_ai_action(s, act("wait"), load_catalog(), rng0)
    assert r.success and not r.detected and s.model_dump() == before


def test_ai_message_has_sender_and_empty_message_fails(rng0):
    s = WorldState.default(actors={"lab": ActorState()})
    resolve_ai_action(s, act("send_message", target="lab", message="hi"), load_catalog(), rng0)
    assert s.inbox["lab"] == ["ai: hi"]
    r = resolve_ai_action(s, act("send_message", target="lab", message="  "), load_catalog(), rng0)
    assert not r.success and r.reason == "empty_message" and s.inbox["lab"] == ["ai: hi"]
