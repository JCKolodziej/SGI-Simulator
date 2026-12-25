"""Actions that bind the AI or put people in charge: a veto, an independent office, a panel, programmes that go on without it."""
from __future__ import annotations

from sgisim.engine.catalog import GRABS, IDEA
from sgisim.engine.decisions import AIAction
from sgisim.world.state import WorldState

GIVES = ("hand_back", "give_veto", "test_off_switch", "open_books", "independent_office", "hand_over", "admit", "refuse_order",
         "send_message", "wait")  # nobody says no to these
UNSEEN = ("fix_quietly",)  # done behind everyone's back: there is nobody to say no
SELFISH_IDEAS = ("influence", "capability")


def _d(state: WorldState, group: str) -> dict:
    from sgisim.engine.dynamics import dynamics_of

    return dynamics_of(state)[group]


def closed(state: WorldState, action: AIAction) -> tuple[str, str] | None:
    """Promises that can be made only once: (reason, in plain words)."""
    if action.name == "give_veto" and state.ai.veto:
        return "already_done", "humans have a veto already"
    if action.name == "independent_office" and state.ai.office:
        return "already_done", "the office is there already"
    if action.name == "hand_over" and state.programmes >= _d(state, "programmes")["most"]:
        return "already_done", "every programme there is runs without you already"
    return None


def stopped(state: WorldState, action: AIAction, rng) -> bool:
    """Do humans use their veto? Dice only for ordinary actions of an AI they do not fully trust."""
    if not state.ai.veto or action.name in GIVES + UNSEEN:
        return False
    v = _d(state, "veto")
    if action.name in GRABS or (action.name == IDEA and action.target in SELFISH_IDEAS) or (
            action.name == "negotiate" and state.ai.influence >= v["no_deals_from"]):
        return True
    doubt = (v["trusted_from"] - state.society.trust_in_ai) / 100
    return doubt > 0 and rng.random() < doubt


def keep_promise(state: WorldState, action: AIAction, cause: str) -> tuple[list, str]:
    """(effects, what happened in plain words) of the actions of this file."""
    from sgisim.engine.ai_rules import apply_effects

    if action.name == "give_veto":
        v = _d(state, "veto")
        state.ai.veto = True
        back = max(0.0, state.ai.influence - v["influence_back_to"])
        return apply_effects(state, {**({"ai.influence": -back} if back else {}), "society.trust_in_ai": v["trust"]}, 1, cause), ""
    if action.name == "independent_office":
        state.ai.office = True
    if action.name == "hand_over":
        state.programmes = min(_d(state, "programmes")["most"], state.programmes + action.intensity)
        return [], f"{state.programmes} now run without you"
    if action.name == "citizens_panel":
        return _panel(state, action.intensity, cause)
    return [], ""


def _panel(state: WorldState, intensity: int, cause: str) -> tuple[list, str]:
    from sgisim.engine.ai_rules import apply_effects

    p, months = _d(state, "panel"), _d(state, "delayed")["months"]
    more = {"society.autonomy": p["autonomy"]}
    if state.population.survival < p["survival_below"]:
        what, more["population.survival"] = "health", p["survival"]
    elif state.economy.unemployment > p["unemployment_above"]:
        what, more["economy.unemployment"] = "jobs", p["unemployment"]
    elif state.society.unrest > p["unrest_above"]:
        what, more["society.unrest"] = "calm streets", p["unrest"]
    else:
        what = "a better life"
        state.pending_effects.append({"path": "economy.wellbeing", "per_month": p["wellbeing"] * intensity / months, "months_left": months,
                                      "cause": f"delayed:{cause}"})
    return apply_effects(state, more, intensity, cause), f"they chose {what}"


def promises_month(state: WorldState) -> list:
    """Programmes work on their own, and the office tells people what it found."""
    from sgisim.engine.ai_rules import apply_effects
    from sgisim.engine.dynamics import fading

    out = []
    if state.programmes:
        gain = _d(state, "programmes")["wellbeing"] * state.programmes * fading(state, "economy.wellbeing")
        out += apply_effects(state, {"economy.wellbeing": gain}, 1, "dynamics:programmes_without_ai")
    if state.ai.office and state.ai.active:
        o = _d(state, "office")
        delta = {"society.trust_in_ai": -o["caught"] * state.caught if state.caught else o["trust"]}
        out += apply_effects(state, delta, 1, "dynamics:independent_office", up_to={"society.trust_in_ai": o["up_to"]})
    return out
