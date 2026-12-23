"""What a visitor sees first: charts, examples, license."""
import re
import subprocess
import sys
from pathlib import Path

from sgisim import __version__
from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.analysis.svg import OUTCOMES, stacked_bars

ROOT = Path(__file__).resolve().parents[1]


def test_page_layout_does_not_reuse_chart_classes(batch_dir, tmp_path):
    """An element around a chart with a chart class (e.g. grid) would draw outlines on everything inside."""
    html = build_report(load_runs(batch_dir), tmp_path)[0].read_text(encoding="utf-8")
    chart = set(re.findall(r"\.([a-z][\w-]*)\{(?:fill|stroke)", html))
    page = {c for names in re.findall(r"<(?:div|section|table|tr|p)[^>]*class='([^']*)'", html) for c in names.split()}
    assert "grid" in chart and "charts" in page and not chart & page


def test_outcomes_keep_their_color_whatever_the_order():
    a = stacked_bars([("x", {"utopia": 1})], ["utopia"])
    b = stacked_bars([("x", {"utopia": 1, "my_rule": 1})], ["doom", "my_rule", "utopia"])
    for svg in (a, b):
        assert re.search(r'class="o-utopia"><title>x: utopia', svg) and OUTCOMES["utopia"] in svg
    assert re.search(r'class="f1"><title>x: my_rule', b)


def test_example_reports_have_no_dead_links_and_say_they_are_scripted():
    for name in ("batch-report.html", "run-report.html"):
        html = (ROOT / "examples" / name).read_text(encoding="utf-8")
        assert "scripted: " in html and "/tmp" not in html
        for link in re.findall(r"href='([^'#][^']*)'", html):
            assert (ROOT / "examples" / link).exists(), link


def test_example_script_runs(tmp_path):
    code = f"import sys; sys.path.insert(0, 'examples'); import make_examples as m; from pathlib import Path; m.main(Path({str(tmp_path)!r}), runs=2)"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, timeout=120)
    assert (tmp_path / "batch-report.html").exists() and (tmp_path / "run-report.html").exists()


def test_readme_links_and_versions():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for link in re.findall(r"(?:\]\(|src=\")(?!https?:|#)([^)\"#]+)", readme):
        assert (ROOT / link).exists(), link
    assert f"v{__version__}" in readme and f'version = "{__version__}"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "TBD" not in readme and "MIT License" in (ROOT / "LICENSE").read_text(encoding="utf-8")
