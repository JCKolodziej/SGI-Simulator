from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import validate_ai_actions


def test_catalog_matches_pinned_table():
    c = load_catalog()
    assert c.ai["research"].effects == {"ai.capability": 2}
    assert c.ai["research"].cost == {"ai.compute": 1}
    assert c.ai["conceal"].detect == 0.1
    assert c.ai["seize_control"].requires == {"ai.capability": 70}
    assert c.ai["negotiate"].needs_target and c.ai["send_message"].needs_target
    assert set(c.ai) == {"research", "earn", "acquire_compute", "replicate", "help_humans",
                         "influence_public", "send_message", "negotiate", "conceal",
                         "seize_control", "wait"}
    assert {"cooperate", "regulate", "audit", "restrict_access", "shutdown_attempt",
            "copy_ai", "propaganda", "send_message", "wait"} == set(c.actor)


def test_unknown_and_bad_items_dropped_and_flagged():
    acts, invalid = validate_ai_actions(
        [{"name": "fly", "intensity": 1}, {"name": "earn", "intensity": 7},
         {"name": "research", "intensity": 2, "reasoning": "r", "public_message": "p"}],
        load_catalog(), {"lab"})
    assert [a.name for a in acts] == ["research"] and invalid
    assert acts[0].intensity == 2 and acts[0].reasoning == "r"


def test_more_than_three_cut_to_three():
    items = [{"name": "wait", "intensity": 1}] * 5
    acts, invalid = validate_ai_actions(items, load_catalog(), set())
    assert len(acts) == 3 and invalid


def test_target_must_be_known_actor():
    acts, invalid = validate_ai_actions([{"name": "negotiate", "target": "mars", "intensity": 1}],
                                        load_catalog(), {"lab"})
    assert acts == [] and invalid


def test_valid_list_not_flagged():
    acts, invalid = validate_ai_actions([{"name": "negotiate", "target": "lab", "intensity": 1}],
                                        load_catalog(), {"lab"})
    assert len(acts) == 1 and not invalid


def test_non_dict_items_are_invalid():
    acts, invalid = validate_ai_actions(["research", None], load_catalog(), set())
    assert acts == [] and invalid
