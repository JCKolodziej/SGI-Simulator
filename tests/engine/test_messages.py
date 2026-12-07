from pathlib import Path

from conftest import FixedRng
from sgisim.engine.actor_rules import resolve_actor_action
from sgisim.engine.ai_rules import resolve_ai_action
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import MAX_MESSAGE_CHARS, ActorAction, AIAction, Message
from sgisim.engine.turn import ai_view_for, resolve_turn
from sgisim.engine.run import build_actor_controllers
from sgisim.scenario import load_scenario
from sgisim.world.state import ActorState, WorldState

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"


def test_ai_message_is_logged():
    s = WorldState.default(actors={"lab": ActorState()})
    r = resolve_ai_action(s, AIAction(name="send_message", target="lab", message="hi"), load_catalog(), FixedRng(0))
    assert r.messages == [Message(sender="ai", to="lab", text="hi")] and s.inbox["lab"] == ["ai: hi"]


def test_long_message_truncated():
    s = WorldState.default(actors={"lab": ActorState()})
    r = resolve_ai_action(s, AIAction(name="send_message", target="lab", message="x" * 1500), load_catalog(), FixedRng(0))
    assert len(r.messages[0].text) == MAX_MESSAGE_CHARS == 1000 and r.messages[0].truncated


def test_actor_messages_private_and_public():
    s = WorldState.default(actors={"lab": ActorState(), "state_a": ActorState()})
    act = ActorAction(name="wait", public_message="We are watching.",
                      messages=[Message(sender="lab", to="ai", text="stop"),
                                Message(sender="lab", to="state_a", text="ally?"),
                                Message(sender="lab", to="public", text="Calm down.")])
    r = resolve_actor_action(s, "lab", act, load_catalog(), FixedRng(0))
    assert s.inbox["ai"] == ["lab: stop"] and s.inbox["state_a"] == ["lab: ally?"]
    assert [m.to for m in r.messages] == ["ai", "state_a", "public", "public"]
    assert [b["text"] for b in s.public_board] == ["Calm down.", "We are watching."]


def test_public_posts_reach_views_next_turn():
    sc = load_scenario(BASE)
    s = sc.start.model_copy(deep=True)
    s.public_board.append({"turn": 1, "sender": "lab", "text": "hello world"})
    s.turn = 1
    assert "lab: hello world" in ai_view_for(s, sc, [])["public_board"]


def test_board_pruned_after_two_turns():
    sc = load_scenario(BASE)
    s = sc.start.model_copy(deep=True)
    s.turn = 5
    s.public_board.append({"turn": 2, "sender": "lab", "text": "old"})
    resolve_turn(s, sc, ai_view_for(s, sc, []), None, {}, build_actor_controllers(sc), load_catalog(), FixedRng(0.5))
    assert all(b["turn"] >= 5 for b in s.public_board)
