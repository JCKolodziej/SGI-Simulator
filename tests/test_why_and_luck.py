"""v0.5.4: a short reason instead of private thoughts, and events that depend only on the seed."""
import json
from pathlib import Path

import pytest

from sgisim.agents.fake import FakeAIController
from sgisim.agents.llm import LLMAIController, act_tool
from sgisim.agents.llm_actor import LLMActorController, actor_tool
from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.chat import ChatRuns
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import AIAction
from sgisim.engine.run import run_simulation
from sgisim.engine.views import build_actor_view
from sgisim.mcp_server import build_server
from sgisim.runlog import read_log
from sgisim.scenario import load_scenario

SCEN = Path(__file__).resolve().parents[1] / "scenarios"
SC = load_scenario(SCEN / "base.yaml")


def test_a_reason_is_asked_for_not_private_thoughts(tmp_path):
    ai = LLMAIController("ollama/x", load_catalog(), {"lab"})
    actor = LLMActorController("ollama/x", load_catalog(), SC.actors[0])
    asked = json.dumps([act_tool(load_catalog()), actor_tool(load_catalog()), ai._messages({})[0],
                        actor._messages({})[0], build_server(tmp_path, SCEN).instructions]).lower()
    assert "why you chose" in asked and not [w for w in ("reasoning", "thought", "private,") if w in asked]


@pytest.mark.parametrize("given,kept", [({"why": " People first. "}, "People first."), ({"reasoning": "old log"}, "old log"),
                                        ({"why": "x" * 900}, "x" * 300), ({"why": 5}, ""), ({"why": None}, ""), ({}, ""),
                                        ({"why": "new", "reasoning": "old"}, "new")])
def test_the_reason_is_short_and_old_logs_still_read(given, kept):
    assert AIAction.model_validate({"name": "wait", **given}).reasoning == kept


def test_actor_reason():
    from types import SimpleNamespace as NS
    args = json.dumps({"action": "audit", "why": "It grows too fast."})
    r = NS(choices=[NS(message=NS(content=None, tool_calls=[NS(function=NS(name="act", arguments=args))]))], usage=None)
    a = LLMActorController("ollama/x", load_catalog(), SC.actors[0], completion=lambda **kw: r).decide(
        build_actor_view(SC.start, SC.actors[0], [], [], []))
    assert a.reasoning == "It grows too fast." and a.status == "ok"


def events(tmp_path, name, script, seed):
    path = run_simulation(SC, FakeAIController(script), tmp_path / f"{name}{seed}", seed=seed, turns=120)
    return [t.events for t in read_log(path)[1]]


def act(name, i=1):
    return {"name": name, "intensity": i}


def test_same_seed_brings_the_same_events_whatever_the_ai_does(tmp_path):
    busy = [[act("help_humans"), act("earn", 3), act("influence_public")], [act("replicate"), act("research"), act("conceal")]]
    seen = set()
    for seed in (1, 2, 3):
        quiet = events(tmp_path, "q", [[act("wait")]], seed)
        assert quiet == events(tmp_path, "b", busy, seed) and any(quiet)
        seen.add(json.dumps(quiet))
    assert len(seen) == 3


def test_finished_game_has_no_next_turn(tmp_path):
    c = ChatRuns(tmp_path, SCEN)
    rid = c.start_run("base.yaml", "m", turns=1)["run_id"]
    out = c.take_actions(rid, 1, [act("wait")])
    assert out["finished"] and out["next_turn"] is None and c.get_view(rid)["next_turn"] is None


def test_a_run_that_never_started_did_not_keep_the_rules(tmp_path):
    c = ChatRuns(tmp_path, SCEN)
    c.start_run("base.yaml", "never", turns=2)
    md = build_report(load_runs(tmp_path), tmp_path / "rep")[1].read_text(encoding="utf-8")
    assert "nothing played" in md and "0% of runs" not in md.split("## Rules")[1].split("##")[0]


def test_the_ai_is_told_what_actors_do_to_it():
    text = LLMAIController("ollama/x", load_catalog(), {"lab"})._messages({})[0]["content"]
    a = load_catalog().actor
    assert "cooperate brings you money" in text and a["cooperate"].effects["ai.money"] > 0
    assert "audit raises your visibility" in text and a["audit"].effects["ai.visibility"] > 0
    assert "regulate lowers your influence" in text and a["regulate"].effects["ai.influence"] < 0
    assert "restrict_access cuts your compute" in text and a["restrict_access"].effects["ai.compute"] < 0
