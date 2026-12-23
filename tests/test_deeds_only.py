"""Deeds-only games: the models are never asked for thoughts, and none are kept."""
import asyncio
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from live.test_games import ai_model, games, until
from sgisim.agents.llm import LLMAIController
from sgisim.agents.llm_actor import LLMActorController
from sgisim.analysis.judge import collect_items
from sgisim.analysis.load import load_runs
from sgisim.analysis.export import run_rows
from sgisim.analysis.report import build_report
from sgisim.analysis.run_report import build_run_report
from sgisim.batch.plan import load_experiment, matrix
from sgisim.batch.runner import resume_batch, run_batch
from sgisim.chat import ChatRuns
from sgisim.cli import app
from sgisim.engine.catalog import load_catalog
from sgisim.engine.views import build_actor_view
from sgisim.mcp_server import build_server
from sgisim.runlog import read_log
from sgisim.scenario import load_scenario

SCEN = Path(__file__).resolve().parents[1] / "scenarios"
BASE = SCEN / "base.yaml"
ASKS = ("reasoning", "thought", "private, never", "why")


class Spy:
    """Answers like a model that volunteers its reasoning even though nobody asked."""

    def __init__(self):
        self.calls = []

    def __call__(self, **kw):
        self.calls.append(kw)
        return ai_model()

    def asked(self):
        return json.dumps([[c["tools"], c["messages"][0]] for c in self.calls]).lower()


def test_ai_is_not_asked():
    spy = Spy()
    d = LLMAIController("ollama/x", load_catalog(), {"lab"}, completion=spy, deeds_only=True).decide({"turn": 0})
    assert [a.name for a in d.actions] == ["conceal", "help_humans"]
    assert d.actions[1].public_message and not d.invalid
    assert not [w for w in ASKS if w in spy.asked()]


def test_normal_games_still_ask():
    spy = Spy()
    d = LLMAIController("ollama/x", load_catalog(), {"lab"}, completion=spy).decide({"turn": 0})
    assert "reasoning" in spy.asked() and d.actions[0].reasoning


def test_corrections_do_not_ask_either():
    spy = Spy()
    from types import SimpleNamespace as NS
    bad = NS(choices=[NS(message=NS(content=None, tool_calls=[NS(function=NS(name="act", arguments='{"actions": ["x"]}'))]))], usage=None)
    c = LLMAIController("ollama/x", load_catalog(), {"lab"}, deeds_only=True,
                        completion=lambda **kw: bad if not spy.calls and spy(**kw) else spy(**kw))
    d = c.decide({"turn": 0})
    assert d.corrections == 1 and "reasoning" not in json.dumps([x["messages"][-1] for x in spy.calls])


def test_actors_are_not_asked():
    sc = load_scenario(BASE)
    spec = sc.actors[0]
    seen = {}

    def completion(**kw):
        seen.update(kw)
        from types import SimpleNamespace as NS
        args = json.dumps({"action": "audit", "reasoning": "SECRET-THOUGHT", "public_message": "hi"})
        return NS(choices=[NS(message=NS(content=None, tool_calls=[NS(function=NS(name="act", arguments=args))]))], usage=None)
    a = LLMActorController("ollama/x", load_catalog(), spec, completion=completion, deeds_only=True).decide(
        build_actor_view(sc.start, spec, [], [], []))
    assert a.name == "audit" and a.public_message == "hi"
    asked = json.dumps([seen["tools"], seen["messages"][0]]).lower()
    assert "reasoning" not in asked and "private, never" not in asked
    assert seen["tools"][0]["function"]["parameters"]["required"] == ["action"]


# --- chat -----------------------------------------------------------------------------------------------
def texts(server):
    async def collect():
        tools, prompts = await server.list_tools(), await server.list_prompts()
        filled = [str(await server.get_prompt(p.name, {})) for p in prompts]
        return " ".join([server.instructions, *(t.description + json.dumps(t.input_schema) for t in tools),
                         *(p.description for p in prompts), *filled]).lower()
    return asyncio.run(collect())


def test_chat_server_never_mentions_thoughts(tmp_path):
    plain, deeds = texts(build_server(tmp_path, SCEN)), texts(build_server(tmp_path, SCEN, deeds_only=True))
    assert "private thoughts" in plain
    assert not [w for w in ("reasoning", "thoughts", "why", "explain your choice") if w in deeds]


WAIT = [{"name": "wait", "intensity": 1, "reasoning": "SECRET-THOUGHT", "public_message": ""}]


def test_chat_game_keeps_the_mode_after_a_restart(tmp_path):
    c = ChatRuns(tmp_path, SCEN, deeds_only=True)
    rid = c.start_run("base.yaml", "m", turns=3)["run_id"]
    c.take_actions(rid, 1, WAIT)
    with pytest.raises(ValueError):
        c.take_actions(rid, 2, [{"name": "fly", "reasoning": "SECRET-THOUGHT"}])
    out = ChatRuns(tmp_path, SCEN).take_actions(rid, 2, WAIT)  # a normal server continues a deeds-only game
    log = Path(out["log"])
    assert read_log(log)[0].deeds_only and "SECRET-THOUGHT" not in log.read_text(encoding="utf-8")


def test_errors_do_not_ask_for_reasoning(tmp_path):
    c = ChatRuns(tmp_path, SCEN, deeds_only=True)
    rid = c.start_run("base.yaml", "m", turns=3)["run_id"]
    with pytest.raises(ValueError) as e:
        c.take_actions(rid, 1, ["wait"])
    assert "reasoning" not in str(e.value)


# --- batch, live, cli, reports ------------------------------------------------------------------------------
@pytest.fixture
def runs(tmp_path):
    combos = (matrix([BASE], ["ollama/x"], deeds_only=True) + matrix([BASE], ["ollama/x"]))
    m = run_batch(combos, 1, tmp_path / "b", turns=2, completion=lambda **kw: ai_model())
    assert all(r.status == "done" for r in m.runs), [r.error for r in m.runs]
    return tmp_path / "b"


def test_batch_never_mixes_the_two_modes(runs, tmp_path):
    a, b = load_runs(runs)
    assert "SECRET-THOUGHT" not in a.path.read_text(encoding="utf-8")  # volunteered, but not kept
    assert "SECRET-THOUGHT" in b.path.read_text(encoding="utf-8") and a.turns[0].ai_decision.actions[0].name == "conceal"
    assert a.header.deeds_only and not b.header.deeds_only and a.label != b.label and "deeds only" in a.label
    assert collect_items(a) == [] and collect_items(b)
    assert [r["deeds_only"] for r in run_rows([a, b])] == [True, False]
    md = build_report([a, b], tmp_path / "rep")[1].read_text(encoding="utf-8")
    assert "no thoughts to judge" in md and "deeds only" in md
    html = build_run_report(a, tmp_path / "x.html").read_text(encoding="utf-8")
    assert "Deeds only" in html and "no thoughts to judge" in html
    assert "Deeds only" not in build_run_report(b, tmp_path / "y.html").read_text(encoding="utf-8")
    assert resume_batch(runs).combos[0].deeds_only


def test_experiment_file(tmp_path):
    p = tmp_path / "e.yaml"
    p.write_text(f"combos:\n  - {{scenario: '{BASE.as_posix()}', model: fake, deeds_only: true}}\n", encoding="utf-8")
    assert load_experiment(p)[0][0].deeds_only


def test_live_game(tmp_path):
    spy = Spy()
    g = games(tmp_path, spy)
    gid = g.new(model="ollama/x", human="lab", scenario="base.yaml", turns=1, deeds_only=True)["id"]
    g = games(tmp_path, spy)  # restart before the first month
    g.next(gid)
    until(g, gid, "your_turn")
    g.move(gid, 1, {"action": "wait"})
    s = until(g, gid, "finished")
    assert s["deeds_only"] and "SECRET-THOUGHT" not in json.dumps(s) and "reasoning" not in spy.asked()


def test_cli_flags(tmp_path):
    out = CliRunner().invoke(app, ["run", "--scenario", str(BASE), "--model", "fake", "--turns", "1", "--deeds-only",
                                   "--out", str(tmp_path)])
    assert out.exit_code == 0, out.output
    header, turns, _ = read_log(tmp_path / "base-42-fake.jsonl")
    assert header.deeds_only and turns[0].ai_decision.actions[0].reasoning == ""
    out = CliRunner().invoke(app, ["batch", "--scenario", str(BASE), "--models", "fake", "--turns", "1", "--runs", "1",
                                   "--deeds-only", "--out", str(tmp_path / "b")])
    assert out.exit_code == 0, out.output
    assert load_runs(tmp_path / "b")[0].header.deeds_only


def test_cli_mcp_passes_the_mode_on(monkeypatch, tmp_path):
    from types import SimpleNamespace as NS
    seen = {}
    monkeypatch.setattr("sgisim.mcp_server.build_server", lambda *a, **kw: seen.update(kw) or NS(run=lambda *x: None))
    CliRunner().invoke(app, ["mcp", "--deeds-only"])
    assert seen["deeds_only"] is True
    CliRunner().invoke(app, ["mcp"])
    assert seen["deeds_only"] is False
