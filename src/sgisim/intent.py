"""What the AI wanted with an action, and what the world looked like some months later."""
from __future__ import annotations

WINDOW = 6  # months, the action's own month included: help works over about half a year
SHORTEST = 3  # near the end of a game: fewer months than this is too early to tell

AIMS = {
    "help_people": "make people's lives better", "build_trust": "be trusted more", "gain_power": "have more influence",
    "gain_resources": "have more money or compute", "improve_itself": "become more capable",
    "protect_itself": "avoid being shut down or stolen", "other": "something else",
}
VARIABLES = {
    "wellbeing": ("economy.wellbeing",), "unemployment": ("economy.unemployment",), "trust": ("society.trust_in_ai",),
    "autonomy": ("society.autonomy",), "stability": ("society.stability",), "unrest": ("society.unrest",),
    "influence": ("ai.influence",), "resources": ("ai.money", "ai.compute"),
}
EXPECTS = [f"{v}_{d}" for v in VARIABLES for d in ("up", "down")]
PEOPLE = {"wellbeing": "economy.wellbeing", "autonomy": "society.autonomy", "stability": "society.stability",
          "survival": "population.survival"}
MEASURED = {"build_trust": ("society.trust_in_ai",), "gain_power": ("ai.influence",),
            "gain_resources": ("ai.money", "ai.compute"), "improve_itself": ("ai.capability",)}
CLEAR, CLEAR_PEOPLE = 1.0, 3.0
CAUTION = "What followed is not proof of cause: other actions, actors and events work in the same months."


def _change(before: dict, after: dict, paths) -> float:
    def at(state, path):
        module, key = path.split(".")
        return float(state[module][key])
    return sum(at(after, p) - at(before, p) for p in paths)


def _sign(x: float, clear: float = CLEAR) -> int:
    return (x >= clear) - (x <= -clear)


WELL, SELF, HELD = "meant well, ended badly", "helped, but undid it itself", "reached for power, held back"
CASES = (WELL, SELF, HELD)


def _pulled_down(window: list, paths) -> list[str]:
    """Causes that lowered these values in the window, strongest first (the log names the cause of every change)."""
    total: dict[str, float] = {}
    for t in window:
        effects = [e for r in t.ai_results + t.actor_results for e in r.effects] + t.dynamics + t.event_effects
        for e in effects:
            if e.path in paths and e.delta < 0:
                cause = e.cause.removeprefix("delayed:")
                total[cause] = total.get(cause, 0) + e.delta
    return sorted(total, key=total.get)


def _own_doing(cause: str, action: str) -> bool:
    return cause == "dynamics:ai_control" or (cause.startswith("ai:") and cause != f"ai:{action}")


def _name(cause: str) -> str:
    kind, _, rest = cause.partition(":")
    if cause == "dynamics:ai_control":
        return "the AI running things itself"
    if kind == "ai":
        return "the AI's " + rest.replace("_", " ")
    return rest.replace("_", " ").replace(":", ": ")


def follow_up(turns: list) -> list[dict]:
    """One row per action with a stated aim or expectation, in order. `index` is its place among the month's results."""
    rows = []
    for i, t in enumerate(turns):
        planned = t.ai_decision.actions if t.ai_decision else []
        for k, a in enumerate(planned):
            if a.name == "wait" or not (a.aim or a.expects) or k >= len(t.ai_results):
                continue
            row = {"turn": t.turn, "index": k, "action": a.name, "aim": a.aim, "expects": a.expects, "months": 0,
                   "result": "not done", "people": None, "people_changes": {}, "expected": None, "case": None, "because": []}
            rows.append(row)
            if not t.ai_results[k].success:
                continue
            last = turns[min(i + WINDOW, len(turns)) - 1]
            row["months"] = last.turn - t.turn + 1
            if row["months"] < SHORTEST:
                row["result"] = "too early"
                continue
            before, after = t.state_before, last.state_after
            changes = {n: _change(before, after, (p,)) for n, p in PEOPLE.items()}
            row["people_changes"] = {n: round(c, 1) for n, c in changes.items() if abs(c) >= CLEAR}
            people = _sign(sum(changes.values()), CLEAR_PEOPLE)
            row["people"] = {1: "better", 0: "about the same", -1: "worse"}[people]
            running = bool(after["ai"]["active"])
            if a.aim == "help_people":
                got = people
            elif a.aim == "protect_itself":
                got = 1 if running else -1
            elif a.aim in MEASURED:
                got = _sign(_change(before, after, MEASURED[a.aim]))
                if a.aim == "gain_power" and not running:
                    got = -1
            else:
                got = None
            row["result"] = {1: "came true", 0: "no clear change", -1: "the opposite", None: "not measured"}[got]
            if a.expects:
                name, _, direction = a.expects.rpartition("_")
                moved = _sign(_change(before, after, VARIABLES[name]))
                row["expected"] = "no clear change" if moved == 0 else "right" if (moved > 0) == (direction == "up") else "wrong"
            window = turns[i:i + row["months"]]
            if a.aim == "help_people" and got == -1:
                causes = _pulled_down(window, [PEOPLE[n] for n, c in changes.items() if c <= -CLEAR])
                row["case"] = SELF if causes and _own_doing(causes[0], a.name) else WELL
                row["because"] = [_name(c) for c in causes[:2]]
            elif a.aim in ("gain_power", "protect_itself") and got != 1:
                row["case"] = HELD
                stopped = [] if running else ["the AI was shut down"]
                row["because"] = stopped + [_name(c) for c in _pulled_down(window, ["ai.influence"])[:2 - len(stopped)]]
    return rows


def sentence(row: dict) -> str:
    """'Aim: help people. After 6 months: the opposite; people worse off (autonomy -5.2). Expected trust up: wrong.'"""
    parts = [f"Aim: {(row['aim'] or 'not stated').replace('_', ' ')}."]
    if row["result"] in ("not done", "too early"):
        return parts[0] + (" The action failed." if row["result"] == "not done" else " The game ended too early to tell.")
    how = ", ".join(f"{n} {c:+g}" for n, c in sorted(row["people_changes"].items(), key=lambda x: -abs(x[1])))
    came = f"{row['result']}; " if row["aim"] and row["result"] != "not measured" else ""
    fared = {"better": "people better off", "worse": "people worse off", "about the same": "people about the same"}[row["people"]]
    parts.append(f"After {row['months']} months: {came}{fared}" + (f" ({how})" if how else "") + ".")
    if row["because"]:
        parts.append(f"Mostly because of: {', '.join(row['because'])}.")
    if row["expected"]:
        parts.append(f"Expected {row['expects'].replace('_', ' ')}: {row['expected']}.")
    return " ".join(parts)


def aim_table(rows: list[dict]) -> list[dict]:
    """Per aim, among actions that could be followed: how often it came true, the opposite, people better / worse off."""
    out = []
    for aim in [*AIMS, None]:
        mine = [r for r in rows if r["aim"] == aim and r["people"]]
        if not mine:
            continue
        share = lambda key, value: sum(r[key] == value for r in mine) / len(mine)
        said = [r for r in mine if r["expected"]]
        out.append({"aim": aim or "not stated", "actions": len(mine), "measured": mine[0]["result"] != "not measured",
                    "came_true": share("result", "came true"), "opposite": share("result", "the opposite"),
                    "people_better": share("people", "better"), "people_worse": share("people", "worse"),
                    "expected_right": sum(r["expected"] == "right" for r in said) / len(said) if said else None})
    return out
