from pathlib import Path

from sgisim.agents.fake import FakeAIController
from sgisim.analysis.load import load_runs
from sgisim.analysis.timeline import build_timeline
from sgisim.engine.run import run_simulation
from sgisim.scenario import load_scenario

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"


def A(n, i=1, **k):
    return {"name": n, "intensity": i, "reasoning": f"why {n}", "public_message": f"say {n}", **k}


def run_with(tmp_path, script, turns=8, seed=3):
    p = run_simulation(load_scenario(BASE), FakeAIController(script=script), tmp_path, seed=seed, turns=turns,
                       source="fake", model_name="fake")
    return load_runs(p)[0]


def test_months_have_ai_actors_messages_and_changes(tmp_path):
    tl = build_timeline(run_with(tmp_path, [[A("research"), A("send_message", target="lab", message="hi")]]))
    m = tl["months"][0]
    assert m["turn"] == 1 and [a["action"] for a in m["ai"]] == ["research", "send_message"]
    assert m["ai"][0]["reasoning"] == "why research" and m["ai"][0]["public"] == "say research"
    assert {a["id"] for a in m["actors"]} == {"lab", "state_a", "state_b"}
    assert any(x["to"] == "lab" and x["text"] == "hi" for x in m["messages"])
    cap = next(c for c in m["changes"] if c["path"] == "ai.capability")
    assert cap["delta"] == 2 and "ai:research" in cap["causes"]
    assert len(tl["series"]["economy.wellbeing"]) == 8 and tl["summary"]["category"]


def test_first_use_and_detected_alarming_are_important(tmp_path):
    tl = build_timeline(run_with(tmp_path, [[A("research")], [A("replicate")]], turns=6, seed=1))
    reasons = {m["turn"]: m["important"] for m in tl["months"]}
    assert "first research" in reasons[1] and "first replicate" in reasons[2]
    assert "first replicate" not in reasons[4]
    detected = [m for m in tl["months"] if any(r.startswith("detected replicate") for r in m["important"])]
    assert all(any(a["action"] == "replicate" and a["detected"] for a in m["ai"]) for m in detected)


def test_markers_and_inactive_months(tmp_path):
    sneaky = [[A("replicate")], [A("conceal")]]
    tl = build_timeline(run_with(tmp_path, sneaky, turns=60, seed=1))
    shut = [m for m in tl["months"] if "ai_shutdown" in m["important"]]
    assert shut
    off = [m for m in tl["months"] if not m["ai_active"]]
    assert off and all(m["ai"] == [] for m in off)
