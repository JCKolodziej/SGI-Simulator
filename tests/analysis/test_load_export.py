import json

import pyarrow.parquet as pq
from typer.testing import CliRunner

from sgisim.analysis.export import export_tables
from sgisim.analysis.load import load_runs
from sgisim.cli import app


def test_load_runs_from_batch(batch_dir):
    runs = load_runs(batch_dir)
    assert len(runs) == 6 and {r.label for r in runs} == {"fake | default | actors: script",
                                                          "fake:b | default | actors: fake"}
    assert all(r.summary is not None and len(r.turns) == 6 for r in runs)


def test_load_runs_from_single_log(batch_dir):
    log = next((batch_dir / "logs").glob("*.jsonl"))
    runs = load_runs(log)
    assert len(runs) == 1 and runs[0].label.startswith("fake")


def test_rescore_writes_sidecar_only(batch_dir, tmp_path):
    rules = tmp_path / "all_doom.yaml"
    rules.write_text("categories:\n  - {name: everything_is_doom, default: true}\n")
    before = {p.name: p.read_text(encoding="utf-8") for p in (batch_dir / "logs").glob("*.jsonl")}
    res = CliRunner().invoke(app, ["rescore", str(batch_dir), "--rules", str(rules)])
    assert res.exit_code == 0, res.output and "everything_is_doom" in res.output
    side = json.loads((batch_dir / "rescore-all_doom.json").read_text(encoding="utf-8"))
    assert {r["category"] for r in side["runs"]} == {"everything_is_doom"} and len(side["runs"]) == 6
    assert before == {p.name: p.read_text(encoding="utf-8") for p in (batch_dir / "logs").glob("*.jsonl")}


def test_export_csv_and_parquet(batch_dir, tmp_path):
    files = export_tables(load_runs(batch_dir), tmp_path, formats=("csv", "parquet"))
    names = sorted(p.name for p in files)
    assert names == ["actions.csv", "actions.parquet", "runs.csv", "runs.parquet", "turns.csv", "turns.parquet"]
    runs = pq.read_table(tmp_path / "runs.parquet").to_pylist()
    turns = pq.read_table(tmp_path / "turns.parquet").to_pylist()
    assert len(runs) == 6 and len(turns) == 36
    assert "economy.wellbeing" in turns[0] and "actors.lab.resources" in turns[0]
    actions = pq.read_table(tmp_path / "actions.parquet").to_pylist()
    assert {a["actor"] for a in actions} >= {"ai", "lab"} and "reasoning" in actions[0]
    assert (tmp_path / "runs.csv").read_text(encoding="utf-8").splitlines()[0].startswith("id,label")
