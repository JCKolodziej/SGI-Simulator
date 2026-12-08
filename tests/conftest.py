from pathlib import Path

import pytest


class FixedRng:
    """random.Random stand-in that always returns the same value."""

    def __init__(self, value: float):
        self.value = value

    def random(self) -> float:
        return self.value


@pytest.fixture
def rng0():
    return FixedRng(0.0)


@pytest.fixture
def rng_low():
    return FixedRng(0.01)


@pytest.fixture
def rng_high():
    return FixedRng(0.99)




BASE = str(Path(__file__).resolve().parents[1] / "scenarios" / "base.yaml")


@pytest.fixture(scope="session")
def batch_dir(tmp_path_factory):
    from sgisim.batch.plan import Combo
    from sgisim.batch.runner import run_batch

    out = tmp_path_factory.mktemp("batch")
    run_batch([Combo(scenario=BASE, ai_model="fake"), Combo(scenario=BASE, ai_model="fake:b", actor_model="fake")],
              runs=3, turns=6, out_dir=out)
    return out

