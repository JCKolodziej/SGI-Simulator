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
    base = next(i for i in items if i["file"] == "base.yaml")
    assert base["id"] == "base" and base["variants"] == ["default"]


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
    before = Path(c.run_status(rid)["log"]).read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="turn 2"):
        c.take_actions(rid, 1, ACT)
    assert Path(c.run_status(rid)["log"]).read_text(encoding="utf-8") == before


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


def test_invalid_actions_are_rejected_and_month_not_played(tmp_path):
    c = runs(tmp_path)
    rid = c.start_run("base.yaml", model_label="m", turns=3)["run_id"]
    with pytest.raises(ValueError) as e:
        c.take_actions(rid, 1, [ACT[0], {"name": "teleport"}])
    assert "unknown action 'teleport'" in str(e.value) and "turn 1" in str(e.value)
    out = c.take_actions(rid, 1, ACT)  # corrected: same turn is still open
    assert out["next_turn"] == 2 and not out["invalid"]
    _, turns, _ = read_log(Path(out["log"]))
    assert turns[0].ai_decision.corrections == 1


def test_after_three_rejections_valid_part_is_played(tmp_path):
    c = runs(tmp_path)
    rid = c.start_run("base.yaml", model_label="m", turns=3)["run_id"]
    bad = [ACT[0], {"name": "teleport"}]
    for _ in range(3):
        with pytest.raises(ValueError):
            c.take_actions(rid, 1, bad)
    out = c.take_actions(rid, 1, bad)
    assert out["invalid"] and [a["action"] for a in out["your_actions"]] == ["help_humans"]
    assert out["next_turn"] == 2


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


def test_tool_errors_reach_the_model_with_their_reason(tmp_path):
    from sgisim.mcp_server import build_server
    server = build_server(runs_dir=tmp_path, scenarios_dir=SCEN)
    from mcp.server.mcpserver.exceptions import ToolError
    with pytest.raises(ToolError, match="unknown run: nope"):
        asyncio.run(server.call_tool("get_view", {"run_id": "nope"}))


def test_concurrent_take_actions_only_one_wins(tmp_path):
    import threading
    c = runs(tmp_path)
    rid = c.start_run("base.yaml", model_label="m", turns=3)["run_id"]
    results = []

    def go():
        try:
            c.take_actions(rid, 1, ACT)
            results.append("ok")
        except ValueError:
            results.append("refused")
    threads = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 1
    _, turns, _ = read_log(Path(c.run_status(rid)["log"]))
    assert [t.turn for t in turns] == [1]


@pytest.mark.parametrize("bad", ["../x", "a/b", "..", "x y"])
def test_run_id_cannot_escape_runs_dir(tmp_path, bad):
    with pytest.raises(ValueError, match="run id"):
        runs(tmp_path).get_view(bad)


@pytest.mark.parametrize("bad", ["/etc/passwd", "../pyproject.toml", "C:\\\\x.yaml"])
def test_scenario_must_be_inside_scenarios_dir(tmp_path, bad):
    with pytest.raises(ValueError, match="scenario"):
        runs(tmp_path).start_run(bad, model_label="m")


def test_actor_models_can_be_disabled(tmp_path):
    c = ChatRuns(runs_dir=tmp_path, scenarios_dir=SCEN, allow_actor_models=False)
    with pytest.raises(ValueError, match="actor models"):
        c.start_run("base.yaml", model_label="m", actor_model="gpt-x")


@pytest.mark.parametrize("kw", [{"turns": 0}, {"turns": -1}, {"turns": 100000}, {"history_turns": 0}])
def test_bad_numbers_refused(tmp_path, kw):
    with pytest.raises(ValueError):
        runs(tmp_path).start_run("base.yaml", model_label="m", **kw)


def test_catalog_sent_once_and_turns_total_consistent(tmp_path):
    c = runs(tmp_path)
    start = c.start_run("base.yaml", model_label="m", turns=3)
    assert "actions_catalog" in start and "actions" not in start["view"]
    assert start["view"]["turns_total"] == 3
    out = c.take_actions(start["run_id"], 1, ACT)
    assert "actions_catalog" not in out and "actions" not in out["view"]
