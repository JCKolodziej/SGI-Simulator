from sgisim.world.state import ActorState, WorldState


def test_apply_clamps_to_range():
    s = WorldState.default()
    applied = s.apply("society.unrest", 500)
    assert s.get("society.unrest") == 100 and applied == 90


def test_money_has_no_upper_cap_but_no_negative():
    s = WorldState.default()
    s.apply("ai.money", 1000)
    assert s.get("ai.money") == 1010
    s.apply("ai.money", -5000)
    assert s.get("ai.money") == 0


def test_actor_paths():
    s = WorldState.default(actors={"lab": ActorState(attitude=20, resources=10, powers=["shutdown"])})
    s.apply("actors.lab.attitude", -200)
    assert s.get("actors.lab.attitude") == -100


def test_default_matches_pinned_start():
    s = WorldState.default()
    assert (s.get("economy.wellbeing"), s.get("economy.unemployment"), s.get("population.survival")) == (60, 6, 100)
    assert s.get("ai.capability") == 50 and s.get("ai.active") is True and s.turn == 0


def test_set_bool_and_value():
    s = WorldState.default()
    s.set("ai.active", False)
    assert s.get("ai.active") is False
    s.set("society.autonomy", 150)
    assert s.get("society.autonomy") == 100


def test_security_and_cooldown_fields_clamp():
    s = WorldState.default(actors={"b": ActorState()})
    assert s.get("ai.security") == 0 and s.get("actors.b.cooldown") == 0
    s.apply("ai.security", 150)
    s.apply("actors.b.cooldown", -3)
    assert s.get("ai.security") == 100 and s.get("actors.b.cooldown") == 0


def test_clamped_floats_stay_floats():
    s = WorldState.default()
    s.apply("society.unrest", -500)
    s.set("society.autonomy", 150)
    assert type(s.get("society.unrest")) is float and type(s.get("society.autonomy")) is float
