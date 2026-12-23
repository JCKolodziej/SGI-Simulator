import json
import re
from pathlib import Path

from typer.testing import CliRunner

from sgisim.agents.fake import FakeAIController
from sgisim.analysis.load import load_runs
from sgisim.analysis.run_report import build_run_report
from sgisim.cli import app
from sgisim.engine.run import run_simulation
from sgisim.scenario import load_scenario

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"
EVIL = '</script><script>alert(1)</script> "quotes" & <b>tags</b>\nnew line'


def run(tmp_path, turns=6, script=None):
    script = script or [[{"name": "research", "intensity": 1, "reasoning": EVIL, "public_message": EVIL}]]
    p = run_simulation(load_scenario(BASE), FakeAIController(script=script), tmp_path, seed=2, turns=turns,
                       source="fake", model_name="fake")
    return load_runs(p)[0]


def embedded(html):
    return json.loads(re.search(r"<script type='application/json' id='run-data'>(.*?)</script>", html, re.S).group(1))


def test_text_cannot_break_out_of_inline_json(tmp_path):
    html = build_run_report(run(tmp_path), tmp_path / "r.html").read_text(encoding="utf-8")
    assert html.count("</script>") == 2 and "alert(1)</script>" not in html
    assert embedded(html)["months"][0]["ai"][0]["reasoning"] == EVIL


def test_sections_and_offline(tmp_path):
    html = build_run_report(run(tmp_path), tmp_path / "r.html", narrative="First part.\n\nSecond part.").read_text(encoding="utf-8")
    for part in ("Over time", "Month by month", "Story", "Only important months", "Category:"):
        assert part in html
    assert "src=" not in html and 'href="http' not in html and "<link" not in html


def test_unfinished_run_renders(tmp_path):
    r = run(tmp_path, turns=4)
    lines = r.path.read_text(encoding="utf-8").splitlines()
    r.path.write_text("\n".join(lines[:-1]) + "\n")  # drop the summary line
    html = build_run_report(load_runs(r.path)[0], tmp_path / "u.html").read_text(encoding="utf-8")
    assert "Category: unfinished" in html


def test_cli_report_on_a_log_makes_run_report(tmp_path):
    r = run(tmp_path)
    res = CliRunner().invoke(app, ["report", str(r.path), "--out", str(tmp_path / "rep")])
    assert res.exit_code == 0, res.output
    assert (tmp_path / "rep" / f"{r.id}.html").exists()


def test_batch_report_links_run_reports(batch_dir, tmp_path):
    res = CliRunner().invoke(app, ["report", str(batch_dir), "--out", str(tmp_path / "rep")])
    assert res.exit_code == 0, res.output
    pages = list((tmp_path / "rep" / "runs").glob("*.html"))
    assert len(pages) == 6
    html = (tmp_path / "rep" / "report.html").read_text(encoding="utf-8")
    assert all(f"runs/{p.name}" in html for p in pages)
