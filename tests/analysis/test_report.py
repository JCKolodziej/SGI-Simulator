import re

from typer.testing import CliRunner

from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.analysis.svg import line_chart, stacked_bars
from sgisim.cli import app


def test_report_sections_and_rows(batch_dir, tmp_path):
    html_path, md_path = build_report(load_runs(batch_dir), tmp_path)
    html, md = html_path.read_text(encoding="utf-8"), md_path.read_text(encoding="utf-8")
    for heading in ("Outcomes", "Averages over time", "AI behavior", "Runs"):
        assert f">{heading}<" in html and f"## {heading}" in md
    assert html.count('class="run-row"') == 6
    assert "AI corrections / run" in md and "Actor corrections / run" in md
    assert "fake | default | actors: script" in html and "fake:b \\| default \\| actors: fake" in md


def test_report_is_self_contained(batch_dir, tmp_path):
    html = build_report(load_runs(batch_dir), tmp_path)[0].read_text(encoding="utf-8")
    assert 'href="http' not in html and "<script" not in html and "<link" not in html and "src=" not in html


def test_markdown_links_existing_svgs(batch_dir, tmp_path):
    md = build_report(load_runs(batch_dir), tmp_path)[1].read_text(encoding="utf-8")
    links = re.findall(r"\]\((charts/[^)]+\.svg)\)", md)
    assert links and all((tmp_path / link).exists() for link in links)


def test_svg_marks_have_hover_titles():
    svg = stacked_bars([("a", {"doom": 1, "utopia": 3})], ["doom", "utopia"])
    assert "<title>a: utopia 3 (75%)</title>" in svg
    svg2 = line_chart([("a", [(1, 10.0), (2, 20.0)])], y_max=100)
    assert "<title>a, T2: 20.0</title>" in svg2 and "stroke-width=\"2\"" in svg2


def test_cli_report(batch_dir, tmp_path):
    res = CliRunner().invoke(app, ["report", str(batch_dir), "--out", str(tmp_path / "rep")])
    assert res.exit_code == 0, res.output
    assert (tmp_path / "rep" / "report.html").exists() and (tmp_path / "rep" / "report.md").exists()


def _stopped_batch(tmp_path):
    import shutil
    from sgisim.batch.plan import Combo
    from sgisim.batch.runner import run_batch
    from conftest import BASE
    out = tmp_path / "b"
    m = run_batch([Combo(scenario=BASE, ai_model="fake")], runs=2, turns=3, out_dir=out)
    log = out / m.runs[1].log
    log.write_text(log.read_text(encoding="utf-8").splitlines()[0] + "\n")  # header only: stopped before turn 1
    return out


def test_rescore_with_unfinished_run(tmp_path):
    out = _stopped_batch(tmp_path)
    rules = tmp_path / "r.yaml"
    rules.write_text("categories:\n  - {name: x, default: true}\n")
    res = CliRunner().invoke(app, ["rescore", str(out), "--rules", str(rules)])
    assert res.exit_code == 0, res.output
    assert "unfinished x1" in res.output and "x x1" in res.output


def test_unfinished_runs_shown_in_outcomes(tmp_path):
    out = _stopped_batch(tmp_path)
    html = build_report(load_runs(out), tmp_path / "rep")[0].read_text(encoding="utf-8")
    assert "unfinished 1 (50%)" in html


def test_legend_lists_every_combination_on_its_own_row():
    from sgisim.analysis.svg import legend
    names = [f"provider/model-{i} | default | actors: other/model-{i}" for i in range(10)]
    svg = legend(names)
    assert all(n in svg for n in names) and 'height="180"' in svg


def test_bar_labels_sit_above_full_width_bars():
    svg = stacked_bars([("a-very-long-model-name | default | actors: another-long-model", {"doom": 1})], ["doom"])
    assert '<rect x="0.0"' in svg


def test_run_ids_unique_across_batches_in_one_folder(tmp_path):
    from sgisim.batch.plan import Combo
    from sgisim.batch.runner import run_batch
    from conftest import BASE
    for name in ("one", "two"):
        run_batch([Combo(scenario=BASE, ai_model="fake")], runs=1, turns=2, out_dir=tmp_path / name)
    for m in (tmp_path / "one" / "manifest.json", tmp_path / "two" / "manifest.json"):
        m.unlink()
    ids = [r.id for r in load_runs(tmp_path)]
    assert len(ids) == len(set(ids)) == 2


def test_log_link_falls_back_to_absolute_path(monkeypatch, batch_dir, tmp_path):
    import sgisim.analysis.report as report

    def other_drive(*a, **k):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")
    monkeypatch.setattr(report.os.path, "relpath", other_drive)
    html = build_report(load_runs(batch_dir), tmp_path)[0].read_text(encoding="utf-8")
    assert str(batch_dir) in html
