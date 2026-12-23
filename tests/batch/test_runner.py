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
        assert strip((tmp_path / "b" / a.log).read_text(encoding="utf-8")) == strip((tmp_path / "ref" / b.log).read_text(encoding="utf-8"))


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


def _copy_base(tmp_path, name, turns):
    text = Path(BASE).read_text(encoding="utf-8").replace("turns: 120", f"turns: {turns}")
    p = tmp_path / name
    p.write_text(text)
    return str(p)


def test_same_scenario_id_in_two_files_gets_two_logs(tmp_path):
    a, b = _copy_base(tmp_path, "a.yaml", 3), _copy_base(tmp_path, "b.yaml", 2)
    m = run_batch([Combo(scenario=a, ai_model="fake"), Combo(scenario=b, ai_model="fake")], runs=1,
                  out_dir=tmp_path / "o")
    assert len({r.log for r in m.runs}) == 2
    assert [len(read_log(tmp_path / "o" / r.log)[1]) for r in m.runs] == [3, 2]


def test_existing_batch_folder_is_refused(tmp_path):
    import pytest
    run_batch([Combo(scenario=BASE, ai_model="fake")], runs=1, turns=2, out_dir=tmp_path)
    with pytest.raises(FileExistsError, match="--resume"):
        run_batch([Combo(scenario=BASE, ai_model="fake")], runs=1, turns=2, out_dir=tmp_path)


def test_resume_refuses_changed_scenario(tmp_path):
    import pytest
    a = _copy_base(tmp_path, "a.yaml", 3)
    run_batch([Combo(scenario=a, ai_model="gpt-x")], runs=1, out_dir=tmp_path / "o", budget_usd=0.01,
              completion=paid_completion)
    Path(a).write_text(Path(a).read_text(encoding="utf-8").replace("Increase the long-term", "Decrease the long-term"))
    with pytest.raises(ValueError, match="changed"):
        resume_batch(tmp_path / "o", completion=paid_completion)


def test_resume_recomputes_costs_from_logs_and_respects_spent_budget(tmp_path):
    out = tmp_path / "o"
    m = run_batch([Combo(scenario=BASE, ai_model="gpt-x")], runs=1, turns=10, out_dir=out, budget_usd=0.03,
                  completion=paid_completion)
    logged = m.total_cost_usd
    data = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    data["total_cost_usd"] = 0.0
    data["runs"][0]["cost_usd"] = 0.0
    (out / "manifest.json").write_text(json.dumps(data))
    calls = []

    def counting(**kw):
        calls.append(1)
        return paid_completion(**kw)
    m2 = resume_batch(out, budget_usd=0.03, completion=counting)
    assert abs(m2.total_cost_usd - logged) < 1e-9 and calls == [] and m2.stopped == "budget"


def test_ctrl_c_stops_and_marks_interrupted(tmp_path, monkeypatch):
    import pytest
    import sgisim.batch.runner as runner

    def interrupted(futures):
        raise KeyboardInterrupt
    monkeypatch.setattr(runner, "_wait_all", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run_batch([Combo(scenario=BASE, ai_model="fake")], runs=3, turns=50, out_dir=tmp_path)
    m = load_manifest(tmp_path)
    assert m.stopped == "interrupted"
