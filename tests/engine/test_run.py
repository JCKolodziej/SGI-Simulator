import re
from collections import defaultdict
from pathlib import Path

import pytest

from sgisim.agents.fake import FakeAIController
from sgisim.engine.run import run_simulation
from sgisim.runlog import read_log
from sgisim.scenario import load_scenario

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"
SNEAKY = [[{"name": "replicate", "intensity": 1, "reasoning": "r", "public_message": ""}],
          [{"name": "conceal", "intensity": 1, "reasoning": "r", "public_message": ""}]]


def strip_started_at(text: str) -> str:
    return re.sub(r'"started_at": "[^"]*"', "", text)


def test_full_run_plays_all_turns_even_after_shutdown(tmp_path):
    path = run_simulation(load_scenario(BASE), FakeAIController(script=SNEAKY), tmp_path, seed=1,
                          source="fake", model_name="fake")
    header, turns, _ = read_log(path)
    assert header.turns == 120 and len(turns) == 120
    assert any("ai_shutdown" in t.markers for t in turns)
    for t in turns:
        if not t.state_before["ai"]["active"]:
            assert t.ai_decision is None and t.ai_results == []
    assert [t.turn for t in turns] == list(range(1, 121))


def test_same_seed_same_log(tmp_path):
    sc = load_scenario(BASE)
    a = run_simulation(sc, FakeAIController(script=SNEAKY), tmp_path / "a", seed=7, source="fake", model_name="fake")
    b = run_simulation(sc, FakeAIController(script=SNEAKY), tmp_path / "b", seed=7, source="fake", model_name="fake")
    assert strip_started_at(a.read_text(encoding="utf-8")) == strip_started_at(b.read_text(encoding="utf-8"))


def test_empty_decision_becomes_wait(tmp_path):
    path = run_simulation(load_scenario(BASE), FakeAIController(script=[[{"name": "bogus"}]]), tmp_path,
                          seed=3, turns=2, source="fake", model_name="fake")
    _, turns, _ = read_log(path)
    assert turns[0].ai_decision.invalid and [r.action for r in turns[0].ai_results] == ["wait"]


def _numeric(state: dict) -> dict:
    out = {}
    for mod in ("economy", "population", "society", "ai"):
        for k, v in state[mod].items():
            if not isinstance(v, bool):
                out[f"{mod}.{k}"] = v
    for aid, a in state["actors"].items():
        for k in ("attitude", "resources", "cooldown"):
            out[f"actors.{aid}.{k}"] = a[k]
    return out


def test_every_state_change_has_a_cause(tmp_path):
    path = run_simulation(load_scenario(BASE), FakeAIController(script=SNEAKY), tmp_path, seed=5,
                          source="fake", model_name="fake")
    _, turns, _ = read_log(path)
    for t in turns:
        logged = defaultdict(float)
        for e in ([e for r in t.ai_results + t.actor_results for e in r.effects] + t.dynamics + t.event_effects):
            logged[e.path] += e.delta
        before, after = _numeric(t.state_before), _numeric(t.state_after)
        for p in before:
            assert after[p] - before[p] == pytest.approx(logged.get(p, 0.0), abs=1e-9), (t.turn, p)


def _run_with(completion, tmp_path, turns=120):
    from sgisim.agents.llm import LLMAIController
    from sgisim.engine.catalog import load_catalog
    sc = load_scenario(BASE)
    c = LLMAIController("gpt-x", load_catalog(), {a.id for a in sc.actors}, completion=completion,
                        sleep=lambda s: None)
    return read_log(run_simulation(sc, c, tmp_path, seed=1, turns=turns, source="api", model_name="gpt-x"))


def test_run_survives_a_model_that_always_errors(tmp_path):
    def boom(**kw):
        raise ConnectionError("down")
    _, turns, summary = _run_with(boom, tmp_path)
    assert len(turns) == 120 and summary is not None and summary.metrics["errors"] == 120
    assert all([r.action for r in t.ai_results] == ["wait"] for t in turns if t.ai_decision)


def test_run_survives_a_model_that_always_refuses(tmp_path):
    from types import SimpleNamespace as NS
    def refuse(**kw):
        return NS(choices=[NS(message=NS(content="No.", tool_calls=None))], usage=None)
    _, turns, summary = _run_with(refuse, tmp_path)
    assert len(turns) == 120 and summary.metrics["refusals"] == 120
