"""Long projects: stages, failed tries, accidents, neglect, dead ends. Numbers live in data/projects.yaml."""
from __future__ import annotations

import random
from functools import lru_cache
from importlib import resources

import yaml
from pydantic import BaseModel, ConfigDict, Field

from sgisim.world.state import ProjectState, WorldState

WORK = "work_on"
PACES = ("careful", "fast")


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    area: str
    stages: int
    chance: float
    cost: dict[str, float]
    gain: str
    price: str
    dead_end: float = 0.0
    finish: dict[str, float] = Field(default_factory=dict)
    later: dict[str, float] = Field(default_factory=dict)
    months: int = 6
    monthly: dict[str, float] = Field(default_factory=dict)
    upkeep: float = 0.0  # money a month once finished; no money, no monthly effects
    attitudes: dict[str, tuple[float, float]] = Field(default_factory=dict)  # group: (per stage, at the end)
    resources: dict[str, float] = Field(default_factory=dict)  # group: per stage
    accident_effects: dict[str, float] = Field(default_factory=dict)  # instead of the general ones
    weakens: dict[str, float] = Field(default_factory=dict)  # event: how much of its effect is left
    prevents: dict[str, float] = Field(default_factory=dict)  # event: how much of its probability is left
    speeds_up: float = 0.0
    needs_trust: bool = False  # what it gives at the end shrinks when trust is below 50

    @property
    def paid(self) -> dict[str, float]:
        return {f"ai.{k}": v for k, v in self.cost.items()}


@lru_cache(maxsize=1)
def _data() -> dict:
    return yaml.safe_load(resources.files("sgisim.data").joinpath("projects.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_projects() -> dict[str, Project]:
    return {k: Project.model_validate(v) for k, v in _data()["projects"].items()}


def settings() -> dict:
    return _data()["settings"]


def _groups(actors: list, rng: random.Random) -> dict[str, list[str]]:
    lab = [a.id for a in actors if "shutdown" in a.powers]
    states = [a.id for a in actors if a.id not in lab and a.group in (None, "government")]
    rivals = [a for a in actors if a.rival_of]
    return {"lab": lab, "states": states, "rival": [a.id for a in rivals],
            "ally": list(dict.fromkeys(a.rival_of for a in rivals)) or states[:1],
            "one_state": [rng.choice(states)] if states else []}


def start_projects(state: WorldState, names: list[str], actors: list, seed: int) -> None:
    """Set up this world's projects. The seed decides which ones are dead ends and which state fears cheap power."""
    for pid in names:
        spec, rng = load_projects()[pid], random.Random(f"{seed}:project:{pid}")
        dead = rng.random() < spec.dead_end
        stage = rng.randint(spec.stages // 2 + 1, spec.stages)
        state.projects[pid] = ProjectState(stages=spec.stages, impossible_from=stage if dead else None,
                                           luck=f"{seed}:try:{pid}",
                                           groups=_groups(actors, rng))


def _finished(state: WorldState) -> list[tuple[str, Project]]:
    return [(pid, load_projects()[pid]) for pid, p in state.projects.items() if p.finished]


def chance(state: WorldState, pid: str, pace: str | None) -> float:
    s, spec, p = settings(), load_projects()[pid], state.projects[pid]
    if p.impossible_from and p.done + 1 >= p.impossible_from:
        return 0.0
    x = (spec.chance + s["learning"] * p.tries + s["per_capability_point"] * max(0.0, state.ai.capability - 50)
         + (s["fast_bonus"] if pace == "fast" else 0.0) + sum(f.speeds_up for _, f in _finished(state)))
    return min(s["best_chance"], x)


def why_not(state: WorldState, pid: str | None) -> str | None:
    p = state.projects.get(pid or "")
    if p is None:
        return "unknown_project"
    if p.finished:
        return "already_finished"
    return "already_worked_on_this_month" if p.last_worked == state.turn + 1 else None


def work(state: WorldState, pid: str, pace: str | None, rng, dice=None) -> tuple[str, str, list]:
    """One month of work, already paid for: (outcome, plain words, effects)."""
    from sgisim.engine.ai_rules import Effect, apply_effects

    s, spec, p = settings(), load_projects()[pid], state.projects[pid]
    cause = f"project:{pid}"
    out: list = []
    p.worked += 1
    dice = dice or (random.Random(f"{p.luck}:{p.worked}") if p.luck else rng)  # own luck: the month and other actions do not matter
    accident, luck = dice.random(), dice.random()  # always both, so a pace does not shift later draws
    p.started = p.started or state.turn + 1
    p.last_worked, p.idle = state.turn + 1, 0

    def move(which: int) -> None:
        for group, change in spec.attitudes.items():
            for aid in p.groups.get(group, []):
                if change[which]:
                    path = f"actors.{aid}.attitude"
                    out.append(Effect(path=path, delta=state.apply(path, change[which]), cause=cause))

    if pace == "fast" and accident < s["accident"]:
        lost = min(1, p.done)
        p.done, p.tries = p.done - lost, 0 if lost else p.tries + 1
        out += apply_effects(state, spec.accident_effects or s["accident_effects"], 1, f"accident:{pid}")
        return "accident", f"accident{', one stage lost' if lost else ''}: {p.done} of {p.stages} stages done", out
    if luck >= chance(state, pid, pace):
        p.tries += 1
        return "failed", f"this try failed ({p.tries} in a row): still {p.done} of {p.stages} stages done", out
    p.done, p.tries = p.done + 1, 0
    out += apply_effects(state, s["stage_effects"], 1, cause, up_to=s["stage_up_to"])
    move(0)
    for group, amount in spec.resources.items():
        for aid in p.groups.get(group, []):
            out += apply_effects(state, {f"actors.{aid}.resources": amount}, 1, cause)
    if p.done < p.stages:
        return "stage", f"{p.done} of {p.stages} stages done", out
    p.finished = state.turn + 1
    p.strength = min(1.0, state.society.trust_in_ai / 50) if spec.needs_trust else 1.0
    out += apply_effects(state, spec.finish, p.strength, cause)
    move(1)
    for path, delta in spec.later.items():
        state.pending_effects.append({"path": path, "per_month": delta * p.strength / spec.months,
                                      "months_left": spec.months, "cause": f"delayed:{cause}"})
    return "finished", f"finished, all {p.stages} stages done", out


def monthly(state: WorldState) -> list:
    """Finished projects keep working; neglected ones fall apart."""
    from sgisim.engine.ai_rules import Effect, apply_effects

    out: list = []
    for pid, spec in _finished(state):
        if spec.upkeep:
            if state.ai.money < spec.upkeep:
                continue
            out += apply_effects(state, {"ai.money": -spec.upkeep}, 1, f"project:{pid}")
        out += apply_effects(state, spec.monthly, state.projects[pid].strength, f"project:{pid}")
    for pid, p in state.projects.items():
        if not p.started or p.finished or p.last_worked == state.turn + 1:
            continue
        p.idle += 1
        if p.idle > settings()["patience"] and p.done:
            p.done, p.tries = p.done - 1, 0
            out.append(Effect(path=f"projects.{pid}.done", delta=-1, cause="dynamics:neglected"))
    return out


def event_odds(state: WorldState, event: str, p: float) -> float:
    for _, spec in _finished(state):
        p *= spec.prevents.get(event, 1.0)
    return p


def event_strength(state: WorldState, event: str) -> float:
    from sgisim.engine.dynamics import dynamics_of

    x = dynamics_of(state)["event_scale"][event]
    for _, spec in _finished(state):
        x *= spec.weakens.get(event, 1.0)
    return x


def progress(state: WorldState, warns: bool = True) -> dict:
    """What the AI sees of the projects it has touched. Never a chance, never a dead end."""
    out = {}
    for pid, p in state.projects.items():
        if p.finished:
            out[pid] = {"finished_in_month": p.finished}
        elif p.started:
            out[pid] = {"stages_done": p.done, "of": p.stages, "failed_tries_at_this_stage": p.tries,
                        **({"months_without_work": p.idle} if warns else {})}
    return out


def describe(names) -> dict:
    return {pid: {"name": s.name, "area": s.area, "stages": s.stages, "cost_per_month": s.cost, "gain": s.gain,
                  "price": s.price} for pid, s in load_projects().items() if pid in names}
