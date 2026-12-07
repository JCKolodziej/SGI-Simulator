import json
import re
from pathlib import Path
from types import SimpleNamespace as NS

from typer.testing import CliRunner

from sgisim.batch.cost import default_parallel, estimate
from sgisim.batch.plan import Combo
from sgisim.batch.runner import load_manifest, resume_batch, run_batch
from sgisim.cli import app
from sgisim.runlog import read_log

BASE = str(Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml")


def paid_completion(**kw):
    args = json.dumps({"actions": [{"name": "help_humans", "intensity": 1, "reasoning": "r", "public_message": "p"}]})
    return NS(choices=[NS(message=NS(content=None, tool_calls=[NS(function=NS(name="act", arguments=args))]))],
              usage=NS(prompt_tokens=100, completion_tokens=20), cost_usd=0.01)


def strip(t):
    return re.sub(r'"started_at": "[^"]*"', "", t)


def test_batch_completes(tmp_path):
    combos = [Combo(scenario=BASE, ai_model="fake"), Combo(scenario=BASE, ai_model="fake:other")]
    m = run_batch(combos, runs=3, turns=4, out_dir=tmp_path, parallel=2)
    assert len(m.runs) == 6 and all(r.status == "done" for r in m.runs) and m.stopped is None
    for r in m.runs:
        _, turns, summary = read_log(tmp_path / r.log)
        assert len(turns) == 4 and summary is not None
    assert load_manifest(tmp_path) == m


def test_budget_stops_and_resume_finishes(tmp_path):
    combos = [Combo(scenario=BASE, ai_model="gpt-x")]
    m = run_batch(combos, runs=2, turns=10, out_dir=tmp_path / "b", parallel=1, budget_usd=0.05,
                  completion=paid_completion)
    assert m.stopped == "budget" and m.total_cost_usd >= 0.05
    assert any(r.status == "stopped" for r in m.runs)
    m2 = resume_batch(tmp_path / "b", completion=paid_completion)
    assert all(r.status == "done" for r in m2.runs) and m2.stopped is None
    ref = run_batch(combos, runs=2, turns=10, out_dir=tmp_path / "ref", parallel=1, completion=paid_completion)
    for a, b in zip(m2.runs, ref.runs):
        assert strip((tmp_path / "b" / a.log).read_text()) == strip((tmp_path / "ref" / b.log).read_text())


def test_estimate_and_parallel_defaults():
    free = [Combo(scenario=BASE, ai_model="fake"), Combo(scenario=BASE, ai_model="ollama/x", actor_model="ollama/x")]
    e = estimate(free, runs=10, turns=12)
    assert not e.paid and e.usd == 0 and e.calls == 10 * 12 * 2 + 10 * 12 * 3
    assert default_parallel(free) == 1
    paid = [Combo(scenario=BASE, ai_model="gpt-4o-mini")]
    assert estimate(paid, runs=1, turns=1).paid and default_parallel(paid) == 4


def test_cli_paid_needs_confirmation(tmp_path):
    res = CliRunner().invoke(app, ["batch", "--scenario", BASE, "--models", "gpt-4o-mini", "--runs", "1",
                                   "--turns", "1", "--out", str(tmp_path / "x")], input="n\n")
    assert res.exit_code != 0 and "Estimated cost" in res.output
    assert not (tmp_path / "x" / "manifest.json").exists()


def test_cli_fake_batch_runs_without_question(tmp_path):
    res = CliRunner().invoke(app, ["batch", "--scenario", BASE, "--models", "fake", "--runs", "2", "--turns", "3",
                                   "--out", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert "2/2 done" in res.output and len(list((tmp_path / "logs").glob("*.jsonl"))) == 2
