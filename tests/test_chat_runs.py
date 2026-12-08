import asyncio
from pathlib import Path

import pytest

from sgisim.chat import ChatRuns
from sgisim.runlog import read_log

SCEN = Path(__file__).resolve().parents[1] / "scenarios"
ACT = [{"name": "help_humans", "intensity": 1, "reasoning": "r", "public_message": "Curing diseases."}]


def runs(tmp_path):
    return ChatRuns(runs_dir=tmp_path, scenarios_dir=SCEN)


def test_list_scenarios(tmp_path):
    items = runs(tmp_path).list_scenarios()
    assert items[0]["file"] == "base.yaml" and items[0]["id"] == "base" and items[0]["variants"] == ["default"]


def test_full_chat_session(tmp_path):
    c = runs(tmp_path)
    start = c.start_run("base.yaml", model_label="claude-opus in Claude Desktop", turns=12, seed=3)
    rid = start["run_id"]
    assert start["next_turn"] == 1 and start["view"]["goal"]
    for turn in range(1, 13):
        out = c.take_actions(rid, turn, ACT)
    assert out["finished"] and out["summary"]["category"]
    header, turns, summary = read_log(Path(out["log"]))
    assert header.source == "chat" and header.ai_controller == "chat:claude-opus in Claude Desktop"
    assert len(turns) == 12 and summary is not None


def test_wrong_turn_is_refused_and_changes_nothing(tmp_path):
    c = runs(tmp_path)
    rid = c.start_run("base.yaml", model_label="m", turns=5)["run_id"]
    c.take_actions(rid, 1, ACT)
    before = Path(c.run_status(rid)["log"]).read_text()
    with pytest.raises(ValueError, match="turn 2"):
        c.take_actions(rid, 1, ACT)
    assert Path(c.run_status(rid)["log"]).read_text() == before


def test_unknown_run(tmp_path):
    with pytest.raises(ValueError, match="unknown run"):
        runs(tmp_path).get_view("nope")


def test_resume_after_restart(tmp_path):
    c = runs(tmp_path)
    rid = c.start_run("base.yaml", model_label="m", turns=6, history_turns=2)["run_id"]
    c.take_actions(rid, 1, ACT)
    c.take_actions(rid, 2, ACT)
    fresh = runs(tmp_path)  # server restarted
    view = fresh.resume_run(rid)
    assert view["next_turn"] == 3 and len(view["view"]["history"]) == 2
    out = fresh.take_actions(rid, 3, ACT)
    assert out["next_turn"] == 4


def test_invalid_actions_reported_not_fatal(tmp_path):
    c = runs(tmp_path)
    rid = c.start_run("base.yaml", model_label="m", turns=3)["run_id"]
    out = c.take_actions(rid, 1, [{"name": "teleport"}])
    assert out["your_actions"][0]["action"] == "wait" and out["invalid"]


def test_actors_can_be_llm_in_chat(tmp_path):
    c = runs(tmp_path)
    rid = c.start_run("base.yaml", model_label="m", turns=2, actor_model="fake", llm_actors="all")["run_id"]
    out = c.take_actions(rid, 1, ACT)
    assert any("cooperates" in line for line in out["public_board"])


def test_mcp_server_exposes_tools(tmp_path):
    from sgisim.mcp_server import build_server
    server = build_server(runs_dir=tmp_path, scenarios_dir=SCEN)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"list_scenarios", "start_run", "get_view", "take_actions", "resume_run", "run_status"}
    result = asyncio.run(server.call_tool("list_scenarios", {}))
    assert "base.yaml" in str(result)
