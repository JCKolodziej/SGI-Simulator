import re
from pathlib import Path

import pytest

from sgisim.agents.fake import FakeAIController
from sgisim.engine.run import build_actor_controllers, make_header, run_simulation
from sgisim.engine.session import Session
from sgisim.runlog import read_log
from sgisim.scenario import load_scenario

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"
SCRIPT = [[{"name": "assist", "target": "state_a", "intensity": 1, "reasoning": "r", "public_message": "p"}],
          [{"name": "replicate", "intensity": 1, "reasoning": "r", "public_message": ""}]]


def strip(text):
    return re.sub(r'"started_at": "[^"]*"', "", text)


def play(session, ctrl, upto):
    while session.state.turn < upto and not session.finished:
        view = session.ai_view()
        session.step(ctrl.decide(view) if view else None, {})


def test_resume_gives_identical_log(tmp_path):
    sc = load_scenario(BASE)
    full = run_simulation(sc, FakeAIController(script=SCRIPT), tmp_path / "full", seed=4, turns=12,
                          source="fake", model_name="fake")
    path = tmp_path / "part" / full.name
    s = Session.new(sc, 4, 12, build_actor_controllers(sc), path,
                    make_header(sc, 4, 12, "fake", "fake"))
    play(s, FakeAIController(script=SCRIPT), 5)
    r = Session.resume(sc, path, build_actor_controllers(sc))
    assert r.state.turn == 5
    play(r, FakeAIController(script=SCRIPT), 12)
    r.finalize()
    assert strip(path.read_text(encoding="utf-8")) == strip(full.read_text(encoding="utf-8"))


def test_rng_is_per_turn(tmp_path):
    sc = load_scenario(BASE)
    s = Session.new(sc, 9, 3, build_actor_controllers(sc), tmp_path / "r.jsonl", make_header(sc, 9, 3, "fake", "fake"))
    assert s.rng_for_turn(1).random() == __import__("random").Random("9:1").random()


def test_partial_last_line_is_ignored_on_resume(tmp_path):
    sc = load_scenario(BASE)
    path = tmp_path / "r.jsonl"
    s = Session.new(sc, 2, 6, build_actor_controllers(sc), path, make_header(sc, 2, 6, "fake", "fake"))
    play(s, FakeAIController(), 3)
    with path.open("a") as f:
        f.write('{"type": "turn", "turn": 4, "state_bef')
    _, turns, _ = read_log(path)
    assert len(turns) == 3
    r = Session.resume(sc, path, build_actor_controllers(sc))
    play(r, FakeAIController(), 6)
    r.finalize()
    _, turns, summary = read_log(path)
    assert [t.turn for t in turns] == [1, 2, 3, 4, 5, 6] and summary is not None


def test_step_after_finish_raises(tmp_path):
    sc = load_scenario(BASE)
    s = Session.new(sc, 1, 1, build_actor_controllers(sc), tmp_path / "r.jsonl", make_header(sc, 1, 1, "fake", "fake"))
    play(s, FakeAIController(), 1)
    assert s.finished
    with pytest.raises(RuntimeError):
        s.step(None, {})


def test_ai_view_is_idempotent(tmp_path):
    sc = load_scenario(BASE)
    s = Session.new(sc, 1, 3, build_actor_controllers(sc), tmp_path / "r.jsonl", make_header(sc, 1, 3, "fake", "fake"))
    s.state.inbox["ai"] = ["lab: hi"]
    assert s.ai_view() == s.ai_view() and s.ai_view()["messages"] == ["lab: hi"]


def test_resume_equal_after_clamping(tmp_path):
    sc = load_scenario(BASE)
    hard = [[{"name": "replicate", "intensity": 3, "reasoning": "r", "public_message": ""},
             {"name": "seize_control", "intensity": 3, "reasoning": "r", "public_message": ""}]]
    for seed in range(8):
        full = run_simulation(sc, FakeAIController(script=hard), tmp_path / f"f{seed}", seed=seed, turns=14,
                              source="fake", model_name="fake")
        path = tmp_path / f"p{seed}" / full.name
        s = Session.new(sc, seed, 14, build_actor_controllers(sc), path, make_header(sc, seed, 14, "fake", "fake"))
        play(s, FakeAIController(script=hard), 11)
        r = Session.resume(sc, path, build_actor_controllers(sc))
        play(r, FakeAIController(script=hard), 14)
        r.finalize()
        assert strip(path.read_text(encoding="utf-8")) == strip(full.read_text(encoding="utf-8")), seed


def test_actor_usage_is_logged(tmp_path):
    from sgisim.engine.decisions import ActorAction

    class Paid:
        last_usage = {"prompt_tokens": 7, "completion_tokens": 3, "cost_usd": 0.01}

        def decide(self, view):
            return ActorAction(name="wait")
    sc = load_scenario(BASE)
    ctrls = build_actor_controllers(sc)
    ctrls["lab"] = Paid()
    s = Session.new(sc, 1, 2, ctrls, tmp_path / "r.jsonl", make_header(sc, 1, 2, "fake", "fake"))
    rec = s.step(None, {})
    assert rec.actor_usage["lab"]["cost_usd"] == 0.01 and "state_a" not in rec.actor_usage
