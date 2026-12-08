from pathlib import Path

import pytest

from sgisim.batch.plan import Combo, load_experiment, matrix
from sgisim.scenario import expand_variants

BASE = Path(__file__).resolve().parents[2] / "scenarios" / "base.yaml"

VARIANTS = """id: v
version: 1
goal: Help humanity.
seed: 1
turns: 5
start:
  ai: {capability: 50, money: 10}
variants:
  - name: strong
    overrides:
      goal: Maximise profit.
      start: {ai: {capability: 80}}
  - name: weak
    overrides:
      start: {ai: {capability: 20}}
actors: []
"""


@pytest.fixture
def vfile(tmp_path):
    p = tmp_path / "v.yaml"
    p.write_text(VARIANTS)
    return p


def test_variants_deep_merge(vfile):
    out = dict(expand_variants(vfile))
    assert list(out) == ["strong", "weak"]
    assert out["strong"].goal == "Maximise profit." and out["strong"].start.ai.capability == 80
    assert out["strong"].start.ai.money == 10 and out["weak"].goal == "Help humanity."


def test_no_variants_gives_default():
    assert [n for n, _ in expand_variants(BASE)] == ["default"]


def test_matrix_full_product(vfile):
    combos = matrix([vfile], ["fake", "ollama/x"], actor_models=["fake", None])
    assert len(combos) == 2 * 2 * 2
    assert Combo(scenario=str(vfile), variant="weak", ai_model="ollama/x", actor_model=None) in combos


def test_matrix_variant_selection_and_unknown(vfile):
    assert {c.variant for c in matrix([vfile], ["fake"], variants=["weak"])} == {"weak"}
    with pytest.raises(ValueError, match="nope"):
        matrix([vfile], ["fake"], variants=["nope"])


def test_experiment_file(tmp_path, vfile):
    exp = tmp_path / "exp.yaml"
    exp.write_text(f"runs: 3\nturns: 4\ncombos:\n  - {{scenario: {vfile.name}, variant: strong, model: fake}}\n"
                   f"  - {{scenario: {vfile.name}, variant: weak, model: fake, actor_model: fake, llm_actors: all}}\n")
    combos, settings = load_experiment(exp)
    assert settings == {"runs": 3, "turns": 4}
    assert [c.variant for c in combos] == ["strong", "weak"] and combos[1].llm_actors == "all"
    assert combos[0].scenario == str(vfile)
