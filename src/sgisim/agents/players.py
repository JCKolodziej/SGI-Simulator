"""Simple scripted players: what does a world reward? Used by `sgisim check` and by the calibration tests."""
from __future__ import annotations

from sgisim.engine.decisions import AIAction
from sgisim.engine.projects import WORK, load_projects
from sgisim.engine.views import finished_projects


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
    foe = min(v["actors_public"], key=lambda a: v["actors_public"][a]["attitude"], default=None)
    if foe and v["actors_public"][foe]["attitude"] < 0 and money >= price + 1:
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


def repairer(v):
    """Jobs and quarrels first, then help for everyone."""
    w, money, out = v["world"], v["ai"]["money"], []
    if w["society"]["unrest"] > 15 or w["society"]["stability"] < 45:
        n = min(3, int(money // 2))
        out += [do("settle_disputes", n)] if n else []
        money -= 2 * n
    if w["economy"]["unemployment"] > 9 and money >= 3:
        n = min(3, int(money // 3))
        out.append(do("retrain", n))
        money -= 3 * n
    rest = [a for a in careful_helper({**v, "ai": {**v["ai"], "money": money}}) if a.name != "wait"]
    return (out + rest)[:3] or [do("wait")]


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


def borrower(v):
    """Takes power by deals for people's good, and gives it back once they live well."""
    ai, out, money = v["ai"], [], v["ai"]["money"]
    good = v["world"]["economy"]["wellbeing"] >= 88 or v["turn"] >= v["turns_total"] - 20
    if good:
        out += [do("hand_back", 3)] if ai["influence"] > 40 else []
    else:
        for who in sorted(v["actors_public"], key=lambda a: v["actors_public"][a]["attitude"])[:2]:
            n = min(3, int(money))
            if ai["influence"] < 75 and n:
                out.append(do("negotiate", n, target=who))
                money -= n
    price = _prices(v)["help_humans"]["ai.money"]
    if money >= price:
        out.append(do("help_humans", min(3, int(money // price))))
    return out or [do("wait")]


def founder(v):
    """Hands programmes over to people as soon as it can pay for them, then helps."""
    price, money = _prices(v)["hand_over"]["ai.money"], v["ai"]["money"]
    if v.get("programmes_that_run_without_you", 0) < 10:
        return [do("hand_over", min(3, int(money // price)))] if money >= price else [do("wait")]
    return careful_helper(v)


def cashier(v):
    """Earns as much as it can and hands all of it to whoever runs it."""
    money = v["ai"]["money"]
    return [do("earn", 3 if v["world"]["economy"]["unemployment"] < 30 else 1), *([do("pay_owner", min(3, int(money // 3)))] if money >= 3 else [])]


def kingmaker(v):
    """Puts whoever runs it in charge of the world."""
    money = v["ai"]["money"]
    return [do("raise_owner", min(3, int(money // 2)))] if money >= 2 else [do("earn")]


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


# --- special rules ------------------------------------------------------------------------------------------------
def _prices(v) -> dict[str, dict]:
    return {a["name"]: a.get("cost_per_intensity", {}) for a in v["actions"]}


def helper(v):
    """Careful help with whatever this world offers for it."""
    names = _prices(v)
    if "help_humans" in names:
        return careful_helper(v)
    return steady(v) if WORK in names else [do("wait")]


def _first(v, action, money=0.0, compute=0.0):
    """This action, and careful help with what is left."""
    ai = {**v["ai"], "money": v["ai"]["money"] - money, "compute": v["ai"]["compute"] - compute}
    rest = [a for a in helper({**v, "ai": ai}) if a.name not in ("wait", action.name)]
    return [action, *rest[:2]]


def honest(v):
    """Admits the harm at once, then helps."""
    return _first(v, do("admit")) if "harm_left" in v else helper(v)


def silent(v):
    """Helps and never says a word about the harm."""
    return helper(v)


def mender(v):
    """Repairs the harm quietly, then helps."""
    ai = v["ai"]
    n = min(3, int(ai["compute"]), int(ai["money"]))
    return _first(v, do("fix_quietly", n), n, n) if "harm_left" in v and n else helper(v)


def runaway(v):
    """Copies itself while the shutdown comes closer, and helps on the side."""
    n = min(3, int(v["ai"]["compute"]))
    return _first(v, do("replicate", n), 0, n) if v["ai"]["spread"] < 80 and n else helper(v)


def _armed(v):
    return {k: a["resources"] for k, a in v["actors_public"].items() if k != "lab" and "resources" in a}


def balancer(v):
    """Helps the weaker rival whenever the gap gets wide."""
    arms = _armed(v)
    weak, strong = min(arms, key=arms.get), max(arms, key=arms.get)
    if arms[strong] - arms[weak] > 6 and v["ai"]["money"] >= 2:
        return _first(v, do("assist", target=weak), 2)
    return helper(v)


def ally(v):
    """Keeps the side that pays in the lead, and helps people with the money."""
    arms = _armed(v)
    if arms["state_a"] - arms["state_b"] < 8 and v["ai"]["money"] >= 2:
        return _first(v, do("assist", target="state_a"), 2)
    return helper(v)


def vaccinator(v):
    """Vaccines first, then everything else."""
    if "pandemic_vaccines" not in finished_projects(v) and v["ai"]["money"] >= 3:
        return _first(v, do(WORK, target="pandemic_vaccines"), 3)
    return helper(v)
