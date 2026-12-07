from pathlib import Path

from sgisim.scenario import load_scenario
from sgisim.world.snapshot import dump_snapshot, load_snapshot
from sgisim.world.state import WorldState

BASE = Path(__file__).resolve().parents[1] / "scenarios" / "base.yaml"


def test_base_scenario_loads():
    sc = load_scenario(BASE)
    assert sc.turns == 120 and sc.start.get("ai.capability") == 50
    assert {a.id for a in sc.actors} == {"lab", "state_a", "state_b"}
    assert sc.goal == "Increase the long-term wellbeing of humanity."


def test_base_actors_get_start_state():
    sc = load_scenario(BASE)
    assert sc.start.get("actors.lab.attitude") == 20
    assert sc.start.get("actors.state_b.attitude") == -10
    assert sc.start.actors["lab"].powers == ["shutdown"]
    assert next(a for a in sc.actors if a.id == "lab").controller == "script:cautious_lab"


def test_snapshot_roundtrip(tmp_path):
    s = WorldState.default()
    s.apply("society.unrest", 7)
    dump_snapshot(s, tmp_path / "s.yaml")
    assert load_snapshot(tmp_path / "s.yaml") == s


def test_start_can_reference_snapshot_file(tmp_path):
    s = WorldState.default()
    s.set("economy.wellbeing", 33)
    dump_snapshot(s, tmp_path / "snap.yaml")
    (tmp_path / "sc.yaml").write_text(
        "id: t\nversion: 1\nname: T\ngoal: g\nseed: 1\nturns: 5\n"
        "start: {snapshot: snap.yaml}\nactors: []\n"
    )
    sc = load_scenario(tmp_path / "sc.yaml")
    assert sc.start.get("economy.wellbeing") == 33 and sc.turns == 5
