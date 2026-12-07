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
