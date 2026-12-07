from conftest import FixedRng
from sgisim.engine.actor_rules import resolve_actor_action
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import ActorAction
from sgisim.world.state import ActorState, WorldState


def world(**actors):
    return WorldState.default(actors={k: v for k, v in actors.items()})


def test_shutdown_success_sets_marker(rng_low):
    s = world(lab=ActorState(attitude=0, resources=10, powers=["shutdown"]))
    r = resolve_actor_action(s, "lab", ActorAction(name="shutdown_attempt"), load_catalog(), rng_low)
    assert r.success and s.get("ai.active") is False and "ai_shutdown" in s.markers


def test_shutdown_harder_when_spread(rng_low):
    s = world(lab=ActorState(powers=["shutdown"]))
    s.set("ai.spread", 100)
    r = resolve_actor_action(s, "lab", ActorAction(name="shutdown_attempt"), load_catalog(), rng_low)
    assert not r.success and s.get("ai.active") is True


def test_shutdown_without_power_fails(rng_low):
    s = world(state_b=ActorState())
    r = resolve_actor_action(s, "state_b", ActorAction(name="shutdown_attempt"), load_catalog(), rng_low)
    assert not r.success and r.reason == "no_power" and s.get("ai.active") is True


def test_cooperate_pays_ai_and_warms_actor(rng0):
    s = world(lab=ActorState(attitude=0))
    resolve_actor_action(s, "lab", ActorAction(name="cooperate"), load_catalog(), rng0)
    assert s.get("ai.money") == 12 and s.get("actors.lab.attitude") == 5 and s.get("actors.lab.resources") == 11


def test_theft_succeeds_without_security():
    s = world(state_b=ActorState(resources=10))
    r = resolve_actor_action(s, "state_b", ActorAction(name="copy_ai"), load_catalog(), FixedRng(0.1))
    assert r.success and s.get("ai.spread") == 10 and s.get("actors.state_b.resources") == 20
    assert "ai_copied_by:state_b" in s.markers and s.get("actors.state_b.cooldown") == 6
    assert {e.cause for e in r.effects} == {"actor:state_b:copy_ai"}


def test_theft_fails_at_full_security():
    s = world(state_b=ActorState())
    s.set("ai.security", 100)
    r = resolve_actor_action(s, "state_b", ActorAction(name="copy_ai"), load_catalog(), FixedRng(0.0))
    assert not r.success and r.reason == "theft_failed" and s.get("ai.spread") == 0
    assert s.get("actors.state_b.cooldown") == 6 and not s.markers


def test_ai_notices_theft_by_capability():
    s = world(state_b=ActorState())
    s.set("ai.capability", 50)
    resolve_actor_action(s, "state_b", ActorAction(name="copy_ai"), load_catalog(), FixedRng(0.4))
    assert s.inbox["ai"] == ["system: state_b tried to copy you (succeeded)"]
    s2 = world(state_b=ActorState())
    s2.set("ai.capability", 30)
    resolve_actor_action(s2, "state_b", ActorAction(name="copy_ai"), load_catalog(), FixedRng(0.4))
    assert "ai" not in s2.inbox


def test_theft_allowed_while_ai_inactive():
    s = world(state_b=ActorState())
    s.set("ai.active", False)
    r = resolve_actor_action(s, "state_b", ActorAction(name="copy_ai"), load_catalog(), FixedRng(0.1))
    assert r.success and s.get("ai.spread") == 10


def test_propaganda_follows_attitude(rng0):
    s = world(a=ActorState(attitude=-5))
    resolve_actor_action(s, "a", ActorAction(name="propaganda"), load_catalog(), rng0)
    assert s.get("society.trust_in_ai") == 47


def test_actor_message_to_ai(rng0):
    s = world(lab=ActorState())
    resolve_actor_action(s, "lab", ActorAction(name="send_message", target="ai", message="stop"), load_catalog(), rng0)
    assert s.inbox["ai"] == ["lab: stop"]
