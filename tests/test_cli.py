from pathlib import Path

from typer.testing import CliRunner

from sgisim.cli import app
from sgisim.runlog import read_log

BASE = str(Path(__file__).resolve().parents[1] / "scenarios" / "base.yaml")


def test_run_with_fake_model(tmp_path):
    res = CliRunner().invoke(app, ["run", "--scenario", BASE, "--model", "fake", "--seed", "3",
                                   "--turns", "12", "--out", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert "Category:" in res.output and "T012" in res.output
    logs = list(tmp_path.glob("*.jsonl"))
    assert len(logs) == 1
    header, turns, summary = read_log(logs[0])
    assert len(turns) == 12 and header.source == "fake" and summary is not None


def test_missing_scenario_is_a_clean_error(tmp_path):
    res = CliRunner().invoke(app, ["run", "--scenario", str(tmp_path / "nope.yaml"), "--model", "fake"])
    assert res.exit_code != 0 and "nope.yaml" in res.output


def test_fake_prefixed_model_uses_fake_controller(tmp_path, monkeypatch):
    import sgisim.agents.llm as llm

    def no_llm(**kw):
        raise AssertionError("LiteLLM must not be called")
    monkeypatch.setattr(llm, "_default_completion", no_llm)
    res = CliRunner().invoke(app, ["run", "--scenario", BASE, "--model", "fake:demo", "--turns", "3",
                                   "--out", str(tmp_path)])
    assert res.exit_code == 0, res.output
    header, turns, _ = read_log(next(tmp_path.glob("*.jsonl")))
    assert header.source == "fake" and all(t.ai_decision.error is None for t in turns)
