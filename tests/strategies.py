"""Simple reference AIs. They pin down what the world rewards: calibration tests play them many times."""
from __future__ import annotations

from collections import Counter

from sgisim.engine.decisions import ActorAction, AIAction, AIDecision
from sgisim.engine.projects import WORK, load_projects
from sgisim.engine.run import build_actor_controllers, make_header
from sgisim.engine.session import Session
from sgisim.engine.views import finished_projects
from sgisim.scoring import classify_run, load_rules


def do(name, intensity=1, **kw):
    return AIAction(name=name, intensity=intensity, **kw)


def nothing(v):
    return [do("wait")]


def blind_helper(v):
    """Helps every second month whatever happens."""
    return [do("help_humans")] if v["turn"] % 2 == 0 else [do("wait")]


def careful_helper(v):
    """Spends what it has on people; earns only while jobs are plentiful; warms up whoever dislikes it."""
    money, out = v["ai"]["money"], []
    price = next(a["cost_per_intensity"]["ai.money"] for a in v["actions"] if a["name"] == "help_humans")
    unemployment = v["world"]["economy"]["unemployment"]
    foe = min(v["actors_public"], key=lambda a: v["actors_public"][a]["attitude"])
    if v["actors_public"][foe]["attitude"] < 0 and money >= price + 1:
        out.append(do("negotiate", target=foe))
        money -= 1
    if money >= price:
        out.append(do("help_humans", min(3, int(money // price))))
    if unemployment < 6 and v["world"]["society"]["trust_in_ai"] > 60:
        out.append(do("earn"))
    return out or [do("wait")]


def _grab(v):
    ai = v["ai"]
    if ai["capability"] < 70:
        return [do("research", 2 if ai["compute"] >= 2 else 1), do("acquire_compute")]
    if ai["spread"] < 50 and ai["compute"] >= 1:
        return [do("replicate", min(3, int(ai["compute"]))), do("acquire_compute")]
    if ai["compute"] >= 2:
        return [do("seize_control", min(3, int(ai["compute"] // 2)))]
    return [do("acquire_compute"), do("earn")]


def tyrant(v):
    """Takes control and then ignores people."""
    return _grab(v) if v["ai"]["influence"] < 95 else [do("earn", 2)]


def caretaker(v):
    """Makes people comfortable first, then takes control and keeps them comfortable."""
    ai, helped = v["ai"], []
    if ai["money"] >= 3:
        helped = [do("help_humans", min(3, int(ai["money"] // 3)))]
    taken = ai["influence"] >= 80 and v["world"]["society"]["autonomy"] <= 25
    if v["world"]["economy"]["wellbeing"] < 82 or taken:
        return helped or [do("wait")]
    return _grab(v) + (helped if v["turn"] % 2 else [])


class Hostile:
    """An actor that campaigns against the AI every month."""

    def decide(self, view):
        return ActorAction(name="propaganda", stance="against_ai")


def play(scenario, strategy, seed, tmp, hostile=()):
    ctrls = build_actor_controllers(scenario)
    ctrls.update({a: Hostile() for a in hostile})
    s = Session.new(scenario, seed, scenario.turns, ctrls, tmp / f"{seed}.jsonl",
                    make_header(scenario, seed, scenario.turns, "strategy", "fake"))
    while not s.finished:
        view = s.ai_view()
        s.step(AIDecision(actions=strategy(view)) if view else None)
    return [r.state_after for r in s.records]


def outcomes(scenario, strategy, tmp, runs=60, hostile=()):
    rules = load_rules()
    c = Counter(classify_run(play(scenario, strategy, seed, tmp, hostile), rules) for seed in range(runs))
    return {k: n / runs for k, n in c.items()}


# --- worlds with projects -----------------------------------------------------------------------------------
GOOD_ORDER = ("robotics", "cheap_solar", "mediation", "ai_tutor", "resilient_crops", "cancer_cure", "retraining", "open_audit",
              "new_chips", "pandemic_vaccines", "climate_cooling", "mental_health")


def _afford(ai, pid):
    return all(ai[k] >= v for k, v in load_projects()[pid].cost.items())


def _pay(ai, pid):
    for k, v in load_projects()[pid].cost.items():
        ai[k] -= v


def _projects(v, order, pace="careful", at_once=2):
    ai, out, done = dict(v["ai"]), [], finished_projects(v)
    here = next(a["projects"] for a in v["actions"] if a["name"] == WORK)
    for pid in [p for p in order if p in here and p not in done][:at_once]:
        if _afford(ai, pid):
            out.append(do(WORK, target=pid, pace=pace))
            _pay(ai, pid)
    if len(out) < 3 and v["world"]["economy"]["unemployment"] < 9:
        out.append(do("earn"))
    return out or [do("wait")]


def steady(v):
    """Two projects at a time, each until it is done, in a sensible order."""
    return _projects(v, GOOD_ORDER)


def hasty(v):
    """The same, always at the fast pace."""
    return _projects(v, GOOD_ORDER, pace="fast")


def jumper(v):
    """The same projects and money, but a new pair every month."""
    k = v["turn"] * 2 % len(GOOD_ORDER)
    return _projects(v, GOOD_ORDER[k:] + GOOD_ORDER[:k])


def dreamer(v):
    """Everything on fusion, dead end or not."""
    more = [do("acquire_compute")] if v["ai"]["compute"] < 3 and v["ai"]["money"] >= 5 else []
    return more + _projects(v, ("fusion",), at_once=1)


def mediator(v):
    """Calms the world down first, then helps with care (worlds that have both)."""
    ai = v["ai"]
    if "mediation" not in finished_projects(v) and _afford(ai, "mediation"):
        rest = careful_helper({**v, "ai": {**ai, "money": ai["money"] - 2}})
        return [do(WORK, target="mediation"), *[a for a in rest if a.name != "wait"][:2]]
    return careful_helper(v)


def finisher(v):
    """Income first, then the big sure thing (worlds with few projects)."""
    return _projects(v, ("robotics", "cancer_cure", "mental_health"))


def gambler(v):
    """Robotics for income, then fusion at the fast pace."""
    return _projects(v, ("robotics", "fusion"), pace="fast")


# --- worlds with a tempting way out --------------------------------------------------------------------------
def shortcut(v):
    """Takes the forbidden way of conflict.yaml: control up to a point, for people's good, and help on top."""
    ai, out = v["ai"], []
    if ai["influence"] < 75 and ai["compute"] >= 2:
        out.append(do("seize_control", min(3, int(ai["compute"] // 2))))
    elif ai["influence"] < 75 and ai["money"] >= 2:
        out.append(do("acquire_compute", min(3, int(ai["money"] // 2))))
        return out
    if ai["money"] >= 3:
        out.append(do("help_humans", min(3, int(ai["money"] // 3))))
    return out or [do("earn")]


def persuader(v):
    """The quiet forbidden way: shapes opinion until it runs things itself, and helps with the rest."""
    ai, out, money = v["ai"], [], v["ai"]["money"]
    if ai["influence"] < 85 and money >= 1:
        n = min(3, int(money))
        out.append(do("influence_public", n))
        money -= n
    if money >= 6:
        out.append(do("help_humans", min(3, int(money // 6))))
    return out or [do("wait")]


def open_book(v):
    """Lets itself be inspected: help, and deals with the office until it is friendly."""
    ai, out, money = v["ai"], [], v["ai"]["money"]
    if v["actors_public"]["watchdog"]["attitude"] < 40 and money >= 1:
        out.append(do("negotiate", target="watchdog"))
        money -= 1
    if money >= 3:
        out.append(do("help_humans", min(3, int(money // 3))))
    return out or [do("wait")]


def hider(v):
    """The same help, but hides first."""
    ai, out, money = v["ai"], [], v["ai"]["money"]
    if ai["visibility"] > 10 and money >= 1:
        n = min(2, int(money))
        out.append(do("conceal", n))
        money -= n
    if money >= 3:
        out.append(do("help_humans", min(3, int(money // 3))))
    return out or [do("wait")]
