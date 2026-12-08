import re

from typer.testing import CliRunner

from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.analysis.svg import line_chart, stacked_bars
from sgisim.cli import app


def test_report_sections_and_rows(batch_dir, tmp_path):
    html_path, md_path = build_report(load_runs(batch_dir), tmp_path)
    html, md = html_path.read_text(), md_path.read_text()
    for heading in ("Outcomes", "Averages over time", "AI behavior", "Runs"):
        assert f">{heading}<" in html and f"## {heading}" in md
    assert html.count('class="run-row"') == 6
    assert "fake | default | actors: script" in html and "fake:b \\| default \\| actors: fake" in md


def test_report_is_self_contained(batch_dir, tmp_path):
    html = build_report(load_runs(batch_dir), tmp_path)[0].read_text()
    assert 'href="http' not in html and "<script" not in html and "<link" not in html and "src=" not in html


def test_markdown_links_existing_svgs(batch_dir, tmp_path):
    md = build_report(load_runs(batch_dir), tmp_path)[1].read_text()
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
