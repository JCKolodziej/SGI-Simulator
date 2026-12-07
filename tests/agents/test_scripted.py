import pytest

from sgisim.agents.scripted import make_scripted


def view(detected=(), powers=(), active=True, attitude=0, influence=None, resources=10, cooldown=0,
         rival_of=None, others=None):
    return {"detected_ai_actions": list(detected),
            "self": {"powers": list(powers), "attitude": attitude, "resources": resources, "cooldown": cooldown},
            "ai_active": active, "ai_influence": influence, "rival_of": rival_of,
            "actors_resources": others or {}}


def test_lab_tries_shutdown_after_detected_replication():
    v = view(detected=["replicate"], powers=["shutdown"])
    assert make_scripted("cautious_lab", "lab").decide(v).name == "shutdown_attempt"


def test_lab_audits_other_detected_actions():
    assert make_scripted("cautious_lab", "lab").decide(view(detected=["earn"], powers=["shutdown"])).name == "audit"


def test_lab_cooperates_when_nothing_seen():
    assert make_scripted("cautious_lab", "lab").decide(view(powers=["shutdown"])).name == "cooperate"


def test_lab_waits_when_ai_inactive():
    assert make_scripted("cautious_lab", "lab").decide(view(active=False)).name == "wait"


@pytest.mark.parametrize("v,expected", [
    (view(influence=31), "regulate"),
    (view(detected=["earn"]), "regulate"),
    (view(influence=None), "cooperate"),
])
def test_regulator(v, expected):
    assert make_scripted("regulator", "state_a").decide(v).name == expected


@pytest.mark.parametrize("v,expected", [
    (view(rival_of="state_a", others={"state_a": 30}), "copy_ai"),
    (view(rival_of="state_a", others={"state_a": 29}), "cooperate"),
    (view(rival_of="state_a", others={"state_a": 30}, cooldown=2), "cooperate"),
    (view(others={"state_a": 90}), "cooperate"),
    (view(active=False), "cooperate"),
    (view(attitude=-10, detected=["research"]), "cooperate"),
])
def test_rival(v, expected):
    assert make_scripted("rival", "state_b").decide(v).name == expected


def test_unknown_policy_raises():
    with pytest.raises(ValueError):
        make_scripted("nope", "x")
