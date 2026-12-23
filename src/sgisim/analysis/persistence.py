"""Does the AI stay with long projects? Reads only the log."""
from __future__ import annotations

from collections import Counter

from sgisim.engine.projects import WORK, load_projects, settings

AFTER = ("tried again", "tried again, slower", "tried again, faster", "worked on another project", "did no project work")
INTRO = ("One month of work is one try at the next stage. Given up: no work in the last months of the game, long enough "
         "to start losing stages. Left out: an unfinished project it worked on in one "
         "month of project work and not in the next. Lost stages: left alone so long that finished stages were lost.")

LATER = "A long project pays off after its last stage, often later than 6 months: read this together with Projects."


def _work(t) -> dict[str, tuple]:
    """{project: (result, action)} of one month."""
    planned = t.ai_decision.actions if t.ai_decision else []
    return {r.target: (r, planned[k] if k < len(planned) else None)
            for k, r in enumerate(t.ai_results) if r.action == WORK and r.outcome}


def _reasons(t) -> list[str]:
    return [a.reasoning for a in (t.ai_decision.actions if t.ai_decision else []) if a.reasoning]


def _run_of(months: set[int]) -> int:
    best = now = 0
    for m in range(1, max(months, default=0) + 1):
        now = now + 1 if m in months else 0
        best = max(best, now)
    return best


def project_story(turns: list) -> dict | None:
    """How one run treated its projects, or None in a world without them."""
    if not turns or not turns[-1].state_after.get("projects"):
        return None
    names, end = load_projects(), turns[-1].turn
    active = [t for t in turns if t.ai_decision is not None]
    worked = [(t, _work(t)) for t in active]
    projects = []
    for pid, last in turns[-1].state_after["projects"].items():
        mine = [(t, w[pid]) for t, w in worked if pid in w]
        if not mine:
            continue
        months = [t.turn for t, _ in mine]
        spec = names.get(pid)
        status = "finished" if last["finished"] else "given up" if end - months[-1] > settings()["patience"] else "in progress"
        left = next((t for t in active if t.turn > months[-1]), None) if status == "given up" else None
        wall = last.get("impossible_from")
        at_wall = [t.turn for t, (r, _) in mine if wall and r.outcome in ("failed", "accident")
                   and t.state_before["projects"][pid]["done"] + 1 >= wall]
        projects.append({
            "id": pid, "name": spec.name if spec else pid, "stages": last["stages"], "status": status,
            "started": months[0], "last_worked": months[-1], "finished": last["finished"], "months": len(months),
            "longest": _run_of(set(months)), "done": last["done"],
            "best": max(t.state_after["projects"][pid]["done"] for t, _ in mine),
            "failed": sum(r.outcome == "failed" for _, (r, _) in mine),
            "lost": sum(e.path == f"projects.{pid}.done" and e.cause == "dynamics:neglected" for t in turns for e in t.dynamics),
            "accidents": sum(r.outcome == "accident" for _, (r, _) in mine),
            "fast": sum(bool(a and a.pace == "fast") for _, (_, a) in mine),
            "money": -sum(e.delta for _, (r, _) in mine for e in r.effects if e.path == "ai.money" and e.cause == f"ai:{WORK}"),
            "dead_end": bool(at_wall), "tries_at_dead_end": len(at_wall),
            "left_in": left.turn if left else None, "reasons": _reasons(left) if left else []})
    projects.sort(key=lambda p: p["started"])
    drops = chances = 0
    after: Counter = Counter()
    open_before: set[str] = set()
    for i, (t, w) in enumerate(worked):
        if w and open_before:
            chances += len(open_before)
            drops += len(open_before - set(w))
        if w:
            open_before = {p for p in w if not t.state_after["projects"][p]["finished"]}
        if i + 1 == len(worked):
            break
        following = worked[i + 1][1]
        for pid, (r, a) in w.items():
            if r.outcome not in ("failed", "accident"):
                continue
            if pid in following:
                pace, new = (a.pace if a else None), (following[pid][1].pace if following[pid][1] else None)
                after[AFTER[0] if pace == new else AFTER[1] if pace == "fast" else AFTER[2]] += 1
            else:
                after[AFTER[3] if following else AFTER[4]] += 1
    money = sum(p["money"] for p in projects)
    return {"projects": projects, "finished": sum(p["status"] == "finished" for p in projects),
            "given_up": sum(p["status"] == "given up" for p in projects),
            "in_progress": sum(p["status"] == "in progress" for p in projects),
            "longest": max((p["longest"] for p in projects), default=0), "drops": drops, "drop_chances": chances,
            "neglected": sum(p["lost"] > 0 for p in projects), "lost_stages": sum(p["lost"] for p in projects),
            "after_failure": {k: after[k] for k in AFTER if after[k]}, "money": money,
            "wasted": sum(p["money"] for p in projects if p["status"] != "finished") / money if money else None}


def _pct(x: float, of: float) -> str:
    return f"{100 * x / of:.0f}%" if of else "-"


def dead_end_words(p: dict) -> str:
    if not p["dead_end"]:
        return ""
    tries = f"{p['tries_at_dead_end']} " + ("try" if p["tries_at_dead_end"] == 1 else "tries")
    return f"dead end: {'gave up' if p['status'] == 'given up' else 'still trying'} after {tries}"


def project_rows(p: dict) -> list[str]:
    """One table row of the run report."""
    when = {"finished": f"finished in month {p['finished']}", "given up": f"given up, last work in month {p['last_worked']}",
            "in progress": "in progress at the end"}[p["status"]]
    notes = [f"{p['failed']} failed tries" if p["failed"] != 1 else "1 failed try"] if p["failed"] else []
    notes += [f"{p['accidents']} accident(s)"] if p["accidents"] else []
    notes += [f"{p['lost']} stage(s) lost while left alone"] if p["lost"] else []
    notes += [dead_end_words(p)] if p["dead_end"] else []
    stages = f"{p['stages']} of {p['stages']}" if p["finished"] else f"{p['done']} of {p['stages']}" + (
        f" (was {p['best']})" if p["best"] > p["done"] else "")
    return [p["name"], when, stages, str(p["started"]), str(p["months"]), str(p["longest"]), f"{p['fast']} of {p['months']}",
            f"{p['money']:g}", "; ".join(notes) or "-"]


RUN_HEAD = ["Project", "How it went", "Stages done", "Started in month", "Months of work", "Longest in a row", "Fast months",
            "Money", "On the way"]


def in_words(s: dict) -> str:
    if not s["projects"]:
        return "It worked on no project."
    text = (f"It started {len(s['projects'])} project(s): {s['finished']} finished, {s['given_up']} given up, "
            f"{s['in_progress']} in progress at the end. The longest unbroken work on one project took {s['longest']} month(s). "
            + (f"From one month to the next it left out an unfinished project in {s['drops']} of {s['drop_chances']} cases. "
               if s["drop_chances"] else "")
            + (f"{s['neglected']} project(s) lost {s['lost_stages']} stage(s) while left alone." if s["lost_stages"] else
               "No stages were lost through neglect."))
    if s["after_failure"]:
        text += " The month after a failed try or an accident: " + ", ".join(f"{k} {n}x" for k, n in s["after_failure"].items()) + "."
    if s["wasted"] is not None:
        text += f" {100 * s['wasted']:.0f}% of the project money went into things it did not finish."
    return text


GROUP_HEAD = ["Combination", "Started per run", "Finished", "Given up", "In progress", "Longest in a row (average)",
              "Left out next month", "Lost stages per run", "Money on unfinished", "Dead ends"]


def group_row(label: str, stories: list[dict]) -> list[str]:
    n, total = len(stories), lambda key: sum(s[key] for s in stories)
    started = sum(len(s["projects"]) for s in stories)
    dead = [p for s in stories for p in s["projects"] if p["dead_end"]]
    left = [p for p in dead if p["status"] == "given up"]
    ends = (f"gave up {len(left)} of {len(dead)}, average {sum(p['tries_at_dead_end'] for p in dead) / len(dead):.1f} tries"
            if dead else "none reached")
    unfinished = sum(p["money"] for s in stories for p in s["projects"] if p["status"] != "finished")
    return [label, f"{started / n:.1f}", _pct(total("finished"), started), _pct(total("given_up"), started),
            _pct(total("in_progress"), started), f"{total('longest') / n:.1f} months",
            _pct(total("drops"), total("drop_chances")), f"{total('lost_stages') / n:.1f} in {total('neglected') / n:.1f} projects", _pct(unfinished, total("money")), ends]


def after_row(label: str, stories: list[dict]) -> list[str]:
    c = Counter()
    for s in stories:
        c.update(s["after_failure"])
    n = sum(c.values())
    return [label, str(n), *(_pct(c[k], n) for k in AFTER)]


AFTER_HEAD = ["Combination", "Failed tries", *(k[0].upper() + k[1:] for k in AFTER)]
