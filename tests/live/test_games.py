import json
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from sgisim.batch.plan import Combo
from sgisim.batch.runner import run_batch
from sgisim.live.games import LiveGames, NeedsConfirmation
from sgisim.runlog import read_log

SCEN = Path(__file__).resolve().parents[2] / "scenarios"
SECRET = "SECRET-THOUGHT"


def ai_model(**kw):
    """Hides one action, gets another noticed, and thinks aloud in private."""
    act = lambda n, **k: {"name": n, "intensity": 1, "reasoning": SECRET, "public_message": "", **k}
    actions = [act("conceal"), act("help_humans", public_message="<b>We help.</b>")]
    return NS(choices=[NS(message=NS(content=None, tool_calls=[
        NS(function=NS(name="act", arguments=json.dumps({"actions": actions})))]))], usage=None)


def games(tmp_path, completion=ai_model, **kw):
    return LiveGames(tmp_path, SCEN, completion=completion, **kw)


def until(g, gid, *status):
    for _ in range(500):
        s = g.state(gid)
        if s["status"] in status:
            return s
        time.sleep(0.01)
    raise AssertionError(f"still {s['status']}: {s['error']}")


def start(g, **kw):
    s = g.new(**{"model": "ollama/x", "human": "state_a", "scenario": "base.yaml", "turns": 3, "seed": 1, **kw})
    assert s["status"] == "ready"
    g.next(s["id"])
    return s["id"]


def log(tmp_path, gid):
    return read_log(tmp_path / f"{gid}.jsonl")


def test_a_whole_game(tmp_path):
    g = games(tmp_path)
    gid = start(g)
    for month in (1, 2, 3):
        s = until(g, gid, "your_turn")
        assert s["month"] == month and len(s["worlds"]) == month
        g.move(gid, month, {"action": "regulate", "public_message": "Rules first.",
                            "messages": [{"to": "ai", "text": "Behave."}]})
    s = until(g, gid, "finished")
    assert s["category"] and s["revealed"][0]["ai"][0]["reasoning"] == SECRET
    header, turns, summary = log(tmp_path, gid)
    assert header.source == "live" and header.actor_controllers["state_a"] == "human" and summary
    assert [t.actor_actions["state_a"].name for t in turns] == ["regulate"] * 3
    assert "state_a: Behave." in turns[1].ai_view["messages"]


def test_player_never_sees_secrets_before_the_end(tmp_path):
    g = games(tmp_path)
    gid = start(g, turns=30)
    for month in range(1, 30):
        s = until(g, gid, "your_turn")
        dumped = json.dumps(s)
        assert SECRET not in dumped and "revealed" not in s and "category" not in s and '"ai":' not in dumped
        record = log(tmp_path, gid)[1]
        for known, real in zip(s["months"], record):
            assert known["noticed"] == [r.action for r in real.ai_results if r.detected]
        assert "cooperate" not in json.dumps(s["months"])  # other actors' moves
        g.move(gid, month, {"action": "wait"})


def test_private_messages_between_others_stay_private(tmp_path):
    from sgisim.engine.ai_rules import ActionResult
    from sgisim.engine.decisions import make_message
    from sgisim.live.games import known_month
    from sgisim.runlog import TurnRecord
    r = ActionResult(action="wait", success=True, messages=[make_message("lab", "ai", "psst"), make_message("ai", "state_a", "hi")])
    t = TurnRecord(turn=1, state_before={}, state_after={}, ai_results=[r], markers=["ai_copied_by:state_b", "ai_takeover"])
    k = known_month(t, "state_a")
    assert [m["text"] for m in k["private"]] == ["hi"] and k["markers"] == ["ai_takeover"]


def test_watching_shows_everything_and_goes_month_by_month(tmp_path):
    g = games(tmp_path)
    gid = start(g, human=None)
    s = until(g, gid, "ready")
    assert s["played"] == 1 and s["revealed"][0]["ai"][0]["reasoning"] == SECRET
    with pytest.raises(ValueError, match="watching"):
        g.move(gid, 2, {"action": "wait"})
    g.next(gid)
    assert until(g, gid, "ready")["played"] == 2


def test_only_one_move_per_month_counts(tmp_path):
    g = games(tmp_path)
    gid = start(g)
    until(g, gid, "your_turn")
    g.move(gid, 1, {"action": "audit"})
    with pytest.raises(ValueError, match="already"):
        g.move(gid, 1, {"action": "wait"})
    until(g, gid, "your_turn")
    with pytest.raises(ValueError, match="already"):
        g.move(gid, 1, {"action": "wait"})
    with pytest.raises(ValueError, match="already"):
        g.next(gid)


@pytest.mark.parametrize("move,why", [
    ({"action": "fly"}, "listed"), ({}, "listed"), ("x", "object"), ({"action": "shutdown_attempt"}, "listed"),
    ({"action": "propaganda"}, "for or against"), ({"action": "wait", "messages": [{"to": "state_a", "text": "me"}]}, "who gets"),
    ({"action": "wait", "messages": [{"to": "ai", "text": " "}]}, "needs some text"),
    ({"action": "wait", "messages": [{"to": "ai", "text": "a"}] * 11}, "at most 10"),
    ({"action": "wait", "messages": [{"to": ["ai"], "text": "a"}]}, "who gets"),
    ({"action": "wait", "public_message": "a" * 1001}, "1000"), ({"action": "wait", "public_message": 5}, "text")])
def test_bad_moves_are_explained_and_the_month_stays_open(tmp_path, move, why):
    g = games(tmp_path)
    gid = start(g)
    until(g, gid, "your_turn")
    with pytest.raises(ValueError, match=why):
        g.move(gid, 1, move)
    assert g.state(gid)["status"] == "your_turn"


def test_powers_and_pause(tmp_path):
    g = games(tmp_path)
    lab, b = start(g, human="lab"), start(g, human="state_b")
    assert "shutdown_attempt" in {o["name"] for o in until(g, lab, "your_turn")["now"]["options"]}
    until(g, b, "your_turn")
    g.move(b, 1, {"action": "copy_ai"})
    s = until(g, b, "your_turn")
    assert next(o for o in s["now"]["options"] if o["name"] == "copy_ai")["blocked"]
    with pytest.raises(ValueError, match="pause"):
        g.move(b, 2, {"action": "copy_ai"})


def test_restart_continues_from_the_last_complete_month(tmp_path):
    g = games(tmp_path)
    gid = start(g)
    until(g, gid, "your_turn")
    g.move(gid, 1, {"action": "audit"})
    until(g, gid, "your_turn")  # month 2 open, never finished
    fresh = games(tmp_path)
    s = fresh.state(gid)
    assert s["status"] == "ready" and s["played"] == 1 and s["months"][0]["mine"]["action"] == "audit"
    fresh.next(gid)
    assert until(fresh, gid, "your_turn")["month"] == 2


def test_model_down_stops_the_month_and_can_be_retried(tmp_path):
    broken = [True]

    def completion(**kw):
        if broken[0]:
            raise ConnectionError("Ollama is off")
        return ai_model()
    g = games(tmp_path, completion)
    gid = g.new(model="ollama/x", human="lab", scenario="base.yaml", turns=2)["id"]
    g._open(gid).ai.sleep = lambda s: None
    g.next(gid)
    assert "Ollama is off" in until(g, gid, "error")["error"] and not log(tmp_path, gid)[1]
    broken[0] = False
    g.next(gid)
    until(g, gid, "your_turn")


def test_crash_inside_a_month_goes_back_to_the_saved_state(tmp_path, monkeypatch):
    g = games(tmp_path)
    gid = start(g)
    until(g, gid, "your_turn")
    monkeypatch.setattr("sgisim.engine.turn.apply_dynamics", lambda s: 1 / 0)
    g.move(gid, 1, {"action": "wait"})
    assert "ZeroDivisionError" in until(g, gid, "error")["error"]
    monkeypatch.undo()
    g.next(gid)
    s = until(g, gid, "your_turn")
    assert s["month"] == 1 and s["now"]["ai_active"]
    g.move(gid, 1, {"action": "wait"})
    until(g, gid, "your_turn")
    assert [t.turn for t in log(tmp_path, gid)[1]] == [1]


# --- replay and branches ----------------------------------------------------------------------------
@pytest.fixture
def batch(tmp_path):
    run_batch([Combo(scenario=str(SCEN / "crisis.yaml"), ai_model="fake")], 1, tmp_path / "b", turns=5)
    return next((tmp_path / "b").rglob("*.jsonl")).relative_to(tmp_path).with_suffix("").as_posix()


def test_replay_and_branch_of_a_batch_run(tmp_path, batch):
    g = games(tmp_path)
    s = g.state(batch)
    assert s["status"] == "finished" and len(s["revealed"]) == 5 and s["can_branch"] and len(s["worlds"]) == 6
    before = (tmp_path / f"{batch}.jsonl").read_bytes()
    child = g.new(model="fake", human="lab", parent=batch, month=2)
    assert child["played"] == 2 and child["turns"] == 5 and child["parent"]["month"] == 2
    assert child["worlds"] == s["worlds"][:3] and "crisis" in child["id"]
    g.next(child["id"])
    assert until(g, child["id"], "your_turn")["month"] == 3
    assert (tmp_path / f"{batch}.jsonl").read_bytes() == before


def test_same_choices_after_a_branch_give_the_same_world(tmp_path, batch):
    g = games(tmp_path)
    child = g.new(model="fake", parent=batch, month=2)["id"]
    for played in (3, 4, 5):
        g.next(child)
        s = until(g, child, "ready", "finished")
        assert s["played"] == played
    assert s["worlds"] == g.state(batch)["worlds"]


@pytest.mark.parametrize("month", [-1, 5, 6, None, "2", True])
def test_branch_month_must_exist_and_leave_something_to_play(tmp_path, batch, month):
    with pytest.raises(ValueError, match="month"):
        games(tmp_path).new(model="fake", parent=batch, month=month)


def test_branch_from_the_very_start_and_from_an_open_game(tmp_path, batch):
    g = games(tmp_path)
    assert g.new(model="fake", parent=batch, month=0)["played"] == 0
    gid = start(g)
    until(g, gid, "your_turn")
    g.move(gid, 1, {"action": "audit"})
    until(g, gid, "your_turn")
    assert g.new(model="fake", human="state_a", parent=gid, month=1)["played"] == 1


def test_changed_scenario_cannot_be_branched(tmp_path, batch):
    p = tmp_path / f"{batch}.jsonl"
    p.write_text(p.read_text(encoding="utf-8").replace('"scenario_version": 2', '"scenario_version": 9', 1))
    g = games(tmp_path)
    assert g.state(batch)["can_branch"] is False
    with pytest.raises(ValueError, match="no longer matches"):
        g.new(model="fake", parent=batch, month=1)


# --- limits -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["../x", "/etc/passwd", "", "a\\b", None, "live/none", "x\0"])
def test_ids_stay_inside_the_runs_folder(tmp_path, bad):
    (tmp_path.parent / "x.jsonl").write_text("{}")
    with pytest.raises(ValueError, match="unknown game"):
        games(tmp_path).state(bad)


@pytest.mark.parametrize("kw", [{"scenario": "../base.yaml"}, {"scenario": None}, {"human": "ai"}, {"turns": 0},
                                {"turns": 5000}, {"turns": "3"}, {"seed": "1"}, {"model": ""}, {"model": None}])
def test_bad_settings(tmp_path, kw):
    with pytest.raises(ValueError):
        games(tmp_path).new(**{"model": "fake", "scenario": "base.yaml", **kw})
    assert not list(tmp_path.rglob("*.jsonl"))


def test_paid_models_need_the_flag_and_a_yes(tmp_path):
    kw = {"model": "openai/gpt-x", "human": "lab", "scenario": "base.yaml"}
    with pytest.raises(ValueError, match="--allow-paid"):
        games(tmp_path).new(**kw)
    g = games(tmp_path, allow_paid=True)
    with pytest.raises(NeedsConfirmation, match="120 paid calls"):
        g.new(**kw)
    with pytest.raises(NeedsConfirmation):  # a paid model for the other actors counts too
        g.new(**{**kw, "model": "fake", "actor_model": "openai/gpt-x"})
    assert g.new(**kw, confirm_paid=True)["status"] == "ready"


def test_saved_list_and_report(tmp_path, batch):
    g = games(tmp_path)
    gid = start(g)
    until(g, gid, "your_turn")
    (tmp_path / "junk.jsonl").write_text("not json\n")
    rows = {r["id"]: r for r in g.saved()}
    assert set(rows) == {gid, batch} and rows[batch]["category"] and rows[gid]["category"] is None
    assert rows[gid]["human"] == "state_a" and rows[gid]["played"] == 0
    with pytest.raises(ValueError, match="finished"):
        g.report(gid)
    assert "<html" in g.report(batch).read_text(encoding="utf-8")


def test_llm_actors_play_the_rest(tmp_path):
    g = games(tmp_path)
    gid = start(g, actor_model="fake")
    until(g, gid, "your_turn")
    header = log(tmp_path, gid)[0]
    assert header.actor_controllers == {"lab": "llm:fake", "state_a": "human", "state_b": "llm:fake"}


def test_live_games_are_never_averaged_with_batch_runs(tmp_path, batch):
    from sgisim.analysis.load import load_runs
    games(tmp_path).new(model="fake", human="lab", scenario="crisis.yaml")
    labels = {r.label for r in load_runs(tmp_path)}
    assert len(labels) == 2 and any("live, human: lab" in x for x in labels)
