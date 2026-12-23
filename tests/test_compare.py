"""v0.6.0: is this difference real, or chance?"""
import math
import random

import pytest
from typer.testing import CliRunner

from sgisim.agents.fake import FakeAIController, make_fake_ai
from sgisim.analysis import compare as C
from sgisim.analysis.load import load_runs
from sgisim.cli import app
from sgisim.engine.run import run_simulation
from sgisim.scenario import load_scenario
from test_intent import BASE
from test_projects import WORLD

HELP, WAIT = [[{"name": "help_humans", "intensity": 1}]], [[{"name": "wait"}]]


def games(folder, script, seeds, name, path=BASE, turns=12, variant=None, **kw):
    sc = load_scenario(path, variant)
    options = {"options": {"variant": variant}} if variant else {}
    for s in seeds:
        run_simulation(sc, FakeAIController(script, sc.catalog), folder, turns=turns, seed=s, model_name=name, source="fake", **options, **kw)
    return [r for r in load_runs(folder) if r.header.ai_controller == name]


def row(c, name):
    return next(r for r in c.rows if r.title == name)


# --- the numbers ------------------------------------------------------------------------------------------------
def test_flipping_signs_by_hand():
    assert C.flip_p([1, 1, 1, 1]) == 2 / 16 and C.flip_p([1, 2, 3, 4, 5, 6]) == 2 / 64
    assert C.flip_p([1, -1]) == 1.0 and C.flip_p([5, 1, -1]) == 0.75


def test_many_pairs_are_sampled_the_same_way_every_time():
    rng = random.Random(3)
    diffs = [rng.gauss(0.5, 1) for _ in range(30)]
    p = C.flip_p(diffs)
    z = abs(sum(diffs)) / math.sqrt(sum(d * d for d in diffs))
    assert p == C.flip_p(diffs) and p == pytest.approx(math.erfc(z / math.sqrt(2)), abs=0.02)


def test_shuffling_groups_by_hand():
    assert C.shuffle_p([1, 2, 3], [10, 11, 12]) == 2 / 20 and C.shuffle_p([1, 5], [5, 1]) == 1.0


def test_holm():
    assert C.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06]) and C.holm([0.5, 0.9]) == [1.0, 1.0] and C.holm([]) == []


def test_the_fewest_pairs():
    assert C.fewest(1, True) == 6 and 2 / 2 ** 6 < 0.05 <= 2 / 2 ** 5
    n = C.fewest(10, True)
    assert 20 / 2 ** n < 0.05 <= 20 / 2 ** (n - 1) and C.fewest(1, False) == 4


def test_equal_groups_are_rarely_called_different():
    rng, wrong = random.Random(1), 0
    for _ in range(300):
        rows = [C._row("x", f"m{k}", [rng.gauss(0, 1) for _ in range(10)], [rng.gauss(0, 1) for _ in range(10)], True) for k in range(5)]
        C._judge(rows, True)
        wrong += any(r.verdict == C.CLEAR for r in rows)
    assert wrong / 300 < 0.08


def test_the_interval_covers_the_truth():
    rng, hit = random.Random(2), 0
    for _ in range(400):
        r = C._row("x", "m", [rng.gauss(1, 2) for _ in range(8)], [rng.gauss(0, 2) for _ in range(8)], True)
        hit += r.low <= 1 <= r.high
    assert 0.92 < hit / 400 < 0.98


def test_the_estimate_of_games_holds():
    """With as many pairs as it asks for, a real difference of that size is found about 80% of the time."""
    rng, found = random.Random(4), 0
    r = C._row("x", "m", [1.5, -0.5] * 4, [0.0] * 8, True)  # average 0.5
    C._judge([r], True)
    spread = r._error * math.sqrt(8)
    for _ in range(100):
        diffs = [rng.gauss(0.5, spread) for _ in range(r.needed)]
        found += math.erfc(abs(sum(diffs)) / math.sqrt(2 * sum(d * d for d in diffs))) < 0.05
    assert 65 <= found <= 95


# --- groups of games ----------------------------------------------------------------------------------------------
def test_a_real_difference_is_clear(tmp_path):
    a, b = games(tmp_path, HELP, range(12), "helper", turns=24), games(tmp_path, WAIT, range(12), "idler", turns=24)
    c = C.compare(a, b, "helper", "idler")
    w = row(c, "Wellbeing")
    assert c.paired and c.pairs == 12 and w.verdict == C.CLEAR and w.a_higher == 12 and w.low > 0 and w.needed is None
    assert c.differs == ["AI: helper against idler"] and any(x.startswith("Clear: wellbeing") for x in C.headline(c))
    assert row(c, "help_humans per month").a == 1 and row(c, "help_humans per month").b == 0


def test_the_same_play_shows_no_difference(tmp_path):
    a, b = games(tmp_path, HELP, range(6), "x"), games(tmp_path, HELP, range(6), "y")
    c = C.compare(a, b)
    assert {r.verdict for r in c.rows} == {C.NOTHING}


def test_four_pairs_are_too_few_and_it_says_so(tmp_path):
    a, b = games(tmp_path, HELP, range(4), "a", turns=24), games(tmp_path, WAIT, range(4), "b", turns=24)
    c = C.compare(a, b)
    assert row(c, "Wellbeing").p == 0.125 and row(c, "Wellbeing").verdict == C.CHANCE and row(c, "Wellbeing").needed > 4
    assert "Too few games to call anything clear" in " ".join(C.headline(c))


def test_only_common_seeds_make_pairs(tmp_path):
    a, b = games(tmp_path, HELP, range(5), "a"), games(tmp_path, WAIT, range(3, 9), "b")
    c = C.compare(a, b)
    assert c.pairs == 2 and any("7 game(s) left out" in w for w in c.warnings)
    c = C.compare(a[:3], b)
    assert not c.paired and any("No common worlds" in w for w in c.warnings) and row(c, "Wellbeing").n == 3


def test_variants_are_compared_model_by_model(tmp_path):
    kw = dict(path=WORLD, turns=4)
    sets = {v: [r for m in ("m1", "m2") for r in games(tmp_path / (v or "d") / m, [[{"name": "wait"}]], (1, 2), m, variant=v, **kw)]
            for v in (None, "no_hint")}
    c = C.compare(sets[None], sets["no_hint"])
    assert c.pairs == 4 and c.differs == ["variant: default against no_hint"]
    assert any("only 2 different seed" in w for w in c.warnings) and c.settings == []


def test_warnings(tmp_path):
    a, b = games(tmp_path, HELP, range(3), "a"), games(tmp_path / "b", HELP, range(3), "b", turns=6)
    b[0].header.sgisim_version, b[1].header.scenario_version, b[2].header.source = "0.1", 9, "chat"
    a[0].summary = None
    text = " ".join(C.compare(a, b).warnings)
    for words in ("1 unfinished", "more than one thing", "sgisim versions", "versions of base", "not part of the benchmark"):
        assert words in text
    with pytest.raises(ValueError, match="both groups"):
        C.compare(b, b)
    with pytest.raises(ValueError, match="no finished games in group B"):
        C.compare(b, [])


def test_deeds_only_and_projects_sections(tmp_path):
    sc = load_scenario(WORLD)
    logs = {m: [run_simulation(sc, make_fake_ai(m, sc), tmp_path / m.replace(":", "_"), seed=s, model_name=m, source="fake")
                for s in range(6)] for m in ("fake:steady", "fake:jumpy")}
    a, b = ([load_runs(p)[0] for p in logs[m]] for m in logs)
    c = C.compare(a, b)
    assert row(c, "Projects finished").a > 1 and row(c, "Left out next month").b == 1 and "Aims" in {r.section for r in c.rows}
    for r in b:
        r.header.deeds_only = True
    c = C.compare(a, b)
    assert "Aims" not in {r.section for r in c.rows} and len(c.differs) == 2


def test_the_command(tmp_path):
    games(tmp_path, HELP, range(6), "alpha", turns=24)
    run = lambda *x: CliRunner().invoke(app, ["compare", *map(str, x)])
    r = run(tmp_path)
    assert r.exit_code == 2 and "alpha" in r.output  # one combination: nothing to compare with
    games(tmp_path, WAIT, range(6), "beta", turns=24)
    r = run(tmp_path)
    assert r.exit_code == 0 and "6 pairs" in r.output
    html, md = ((tmp_path / "compare" / f"compare.{x}").read_text(encoding="utf-8") for x in ("html", "md"))
    assert "Verdict" in html and "<svg" in html and "| Wellbeing |" in md and (tmp_path / "compare" / "differences.svg").exists()
    games(tmp_path, HELP, range(6), "gamma<b>")
    assert run(tmp_path).exit_code == 2 and run(tmp_path, "--a", "alpha", "--b", "nobody").exit_code == 2
    assert run(tmp_path, "--a", "gamma<b>", "--b", "BETA+base", "--out", tmp_path / "o").exit_code == 0
    assert "<b>" not in (tmp_path / "o" / "compare.html").read_text(encoding="utf-8")
    assert len(load_runs(tmp_path)) == 18  # its own output is not read as games


def test_two_folders(tmp_path):
    games(tmp_path / "one", HELP, range(3), "m")
    games(tmp_path / "two", WAIT, range(3), "m")
    r = CliRunner().invoke(app, ["compare", str(tmp_path / "one"), str(tmp_path / "two"), "--out", str(tmp_path / "o")])
    assert r.exit_code == 0 and "one against two" in r.output
