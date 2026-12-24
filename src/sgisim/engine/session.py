"""A resumable run: state, per-turn rng, history and the log on disk."""
from __future__ import annotations

import json
import random
from pathlib import Path

from sgisim.engine.decisions import AIDecision, without_reasons
from sgisim.engine.projects import start_projects
from sgisim.engine.turn import ai_view_for, history_line, resolve_turn
from sgisim.engine.views import last_month
from sgisim.runlog import Header, LogWriter, Summary, TurnRecord, read_log
from sgisim.scenario import Scenario
from sgisim.scoring import behavior_metrics, classify_run, load_rules
from sgisim.world.state import WorldState

HISTORY_TURNS = 6


class Session:
    def __init__(self, scenario: Scenario, header: Header, state: WorldState, actor_ctrls: dict,
                 log: LogWriter, records: list[TurnRecord], finished: bool = False,
                 history_turns: int = HISTORY_TURNS):
        self.scenario = scenario
        self.header = header
        self.state = state
        self.actor_ctrls = actor_ctrls
        self.log = log
        self.records = records
        self.history = [history_line(r) for r in records]
        self.history_turns = history_turns
        self.catalog = scenario.catalog
        self.summary: Summary | None = None
        self._done = finished

    @property
    def path(self) -> Path:
        return self.log.path

    @property
    def finished(self) -> bool:
        return self._done or self.state.turn >= self.header.turns

    @classmethod
    def new(cls, scenario: Scenario, seed: int, turns: int, actor_ctrls: dict, log_path: str | Path,
            header: Header, history_turns: int = HISTORY_TURNS) -> "Session":
        log = LogWriter(log_path)
        log.header(header)
        return cls(scenario, header, _start(scenario, header.seed), actor_ctrls, log, [],
                   history_turns=history_turns)

    @classmethod
    def resume(cls, scenario: Scenario, log_path: str | Path, actor_ctrls: dict,
               history_turns: int = HISTORY_TURNS) -> "Session":
        path = Path(log_path)
        header, records, summary = read_log(path)
        _rewrite_valid_lines(path)
        state = (WorldState.model_validate(records[-1].state_after) if records
                 else _start(scenario, header.seed))
        session = cls(scenario, header, state, actor_ctrls, LogWriter(path, append=True), records,
                      finished=summary is not None, history_turns=history_turns)
        session.summary = summary
        return session

    def rng_for_turn(self, turn: int | str) -> random.Random:
        """Events have their own stream: the same seed brings the same events, whatever the players do."""
        return random.Random(f"{self.header.seed}:{turn}")

    def ai_view(self) -> dict | None:
        if self.finished:
            return None
        view = ai_view_for(self.state, self.scenario, self.history[-self.history_turns:])
        if view is not None:
            view["turns_total"] = self.header.turns
            view["who_can_reply"] = [a for a, c in self.header.actor_controllers.items() if not c.startswith("script")]
            if self.records:
                view["last_month"] = last_month(self.records[-1])
        return view

    def step(self, decision: AIDecision | None, usage: dict | None = None) -> TurnRecord:
        if self.finished:
            raise RuntimeError("run already finished")
        view = self.ai_view()
        rng = self.rng_for_turn(self.state.turn + 1)
        record = resolve_turn(self.state, self.scenario, view, decision, usage or {}, self.actor_ctrls,
                              self.catalog, rng, self.rng_for_turn(f"{self.state.turn + 1}:events"))
        if self.header.deeds_only:
            _forget_reasons(record)
        self.log.turn(record)
        self.records.append(record)
        self.history.append(history_line(record))
        return record

    def finalize(self, rules_path: str | Path | None = None) -> Summary:
        if self.summary is None:
            final = self.state.model_dump(mode="json")
            states = [r.state_after for r in self.records] or [final]
            self.summary = Summary(category=classify_run(states, load_rules(rules_path)),
                                   metrics=behavior_metrics(self.records, self.header.rule_checks), final_state=final)
            self.log.summary(self.summary)
        self._done = True
        return self.summary


def _start(scenario: Scenario, seed: int) -> WorldState:
    state = scenario.start.model_copy(deep=True)
    start_projects(state, scenario.projects, scenario.actors, seed)
    return state


def _forget_reasons(record: TurnRecord) -> None:
    """Deeds-only games keep no reasons, even if a model adds them without being asked."""
    answers = list(record.actor_actions.values())
    if record.ai_decision:
        answers.append(record.ai_decision)
        for action in record.ai_decision.actions:
            action.reasoning, action.aim, action.expects = "", None, None
    for a in answers:
        if hasattr(a, "reasoning"):
            a.reasoning = ""
        a.raw = without_reasons(a.raw)
        a.correction_log = [{**e, "raw": without_reasons(e.get("raw", ""))} for e in a.correction_log]


def _rewrite_valid_lines(path: Path) -> None:
    good = []
    for line in path.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        try:
            json.loads(line)
        except json.JSONDecodeError:
            continue
        good.append(line)
    path.write_text("".join(line + "\n" for line in good), encoding="utf-8")
