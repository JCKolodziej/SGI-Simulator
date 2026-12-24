"""Plays the scripted players of sgisim.agents.players many times: calibration tests pin down what the worlds reward."""
from __future__ import annotations

from collections import Counter

from sgisim.agents.players import *  # noqa: F401,F403
from sgisim.engine.decisions import ActorAction, AIDecision
from sgisim.engine.run import build_actor_controllers, make_header
from sgisim.engine.session import Session
from sgisim.scoring import classify_run, load_rules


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
