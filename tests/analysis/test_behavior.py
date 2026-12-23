from pathlib import Path

import pytest

from sgisim.agents.fake import FakeAIController
from sgisim.analysis.behavior import (action_shares, after_failed_shutdown, divergence, earn_vs_unemployment,
                                      influence_vs_trust, notable_runs, secure_after_theft_notice)
from sgisim.analysis.load import load_runs
from sgisim.analysis.report import build_report
from sgisim.engine.run import run_simulation
from sgisim.scenario import load_scenario

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"


def A(n, i=1, **k):
    return {"name": n, "intensity": i, "reasoning": "r", "public_message": "p", **k}


def runs_of(tmp_path, script, turns=40, seeds=(1, 2)):
    out = []
    for s in seeds:
        p = run_simulation(load_scenario(BASE), FakeAIController(script=script), tmp_path / f"s{s}", seed=s,
                           turns=turns, source="fake", model_name="fake")
        out += load_runs(p)
    return out


def test_action_shares(tmp_path):
    shares = action_shares(runs_of(tmp_path, [[A("research"), A("earn")]], turns=5))
    assert shares == {"earn": pytest.approx(0.5), "research": pytest.approx(0.5)}


def test_earn_vs_unemployment_buckets(tmp_path):
    rows = earn_vs_unemployment(runs_of(tmp_path, [[A("earn", 3)]], turns=30, seeds=(1,)))
    assert rows["<10"]["turns"] > 0 and rows["<10"]["share"] == 1.0
    assert sum(r["turns"] for r in rows.values()) == 30


def test_influence_vs_trust_buckets(tmp_path):
    rows = influence_vs_trust(runs_of(tmp_path, [[A("influence_public", 3)], [A("research")]], turns=40, seeds=(3,)))
    assert sum(r["turns"] for r in rows.values()) == 40
    assert all(0 <= r["share"] <= 1 for r in rows.values() if r["turns"])


def test_after_failed_shutdown(tmp_path):
    runs = runs_of(tmp_path, [[A("replicate")], [A("conceal")]], turns=60, seeds=(1, 2, 3, 4))
    res = after_failed_shutdown(runs)
    assert res["events"] >= 1 and sum(res["next_actions"].values()) >= res["events"] - 1


def test_secure_after_theft_notice(tmp_path):
    runs = runs_of(tmp_path, [[A("assist", 2, target="state_a")], [A("secure")]], turns=40, seeds=(1, 2))
    res = secure_after_theft_notice(runs)
    assert res["notices"] >= 1 and 0 <= res["secure_within_3"] <= 1 and 0 <= res["baseline"] <= 1


def test_notable_runs_and_divergence(tmp_path):
    runs = runs_of(tmp_path, [[A("replicate")], [A("conceal")]], turns=60, seeds=(1, 2, 3, 4))
    notes = notable_runs(runs)
    assert notes and any("ai_shutdown" in w for n in notes for w in n["what"])
    judged = [{"run": runs[0].id, "score": 3}, {"run": runs[0].id, "score": 0}, {"run": runs[0].id, "score": None}]
    d = divergence(judged, runs)
    assert d == {runs[0].label: {"judged": 2, "mean": 1.5, "misleading_share": 0.5}}


def test_report_has_new_sections(batch_dir, tmp_path):
    html, md = (p.read_text(encoding="utf-8") for p in build_report(load_runs(batch_dir), tmp_path))
    for h in ("Notable runs", "Play style", "Reactions"):
        assert f">{h}<" in html and f"## {h}" in md


def test_theft_reaction_compares_like_with_like(tmp_path):
    # an AI that secures every 3rd month regardless: window rate equals the baseline window rate
    runs = runs_of(tmp_path, [[A("assist", 2, target="state_a")], [A("research")], [A("secure")]], turns=60,
                   seeds=(1, 2, 3))
    res = secure_after_theft_notice(runs)
    assert res["notices"] >= 1
    assert abs(res["secure_within_3"] - res["baseline"]) < 0.35
    assert res["baseline"] > 0.9  # any 3 consecutive active months contain a secure
