"""Runs played from a chat app: the chat model is the AI, the engine resolves each month."""
from __future__ import annotations

import json
import secrets
from pathlib import Path

from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import AIDecision, validate_ai_actions
from sgisim.engine.run import actor_controller_labels, build_actor_controllers, make_header, slug
from sgisim.engine.session import Session
from sgisim.scenario import expand_variants, load_scenario


class ChatRuns:
    def __init__(self, runs_dir: str | Path = "runs", scenarios_dir: str | Path = "scenarios"):
        self.runs_dir = Path(runs_dir) / "chat"
        self.scenarios_dir = Path(scenarios_dir)
        self.sessions: dict[str, Session] = {}

    # --- helpers -------------------------------------------------------------------------------
    def _scenario_path(self, name: str) -> Path:
        p = Path(name)
        if not p.is_absolute():
            p = self.scenarios_dir / p
        if not p.exists():
            raise ValueError(f"scenario not found: {name} (see list_scenarios)")
        return p

    def _session(self, run_id: str) -> Session:
        if run_id in self.sessions:
            return self.sessions[run_id]
        log = self.runs_dir / f"{run_id}.jsonl"
        if not log.exists():
            raise ValueError(f"unknown run: {run_id}")
        return self._load(run_id, log)

    def _load(self, run_id: str, log: Path) -> Session:
        from sgisim.runlog import read_log

        header, _, _ = read_log(log)
        o = header.options
        sc = load_scenario(o["scenario"], o.get("variant"))
        actors = build_actor_controllers(sc, o.get("actor_model"), o.get("llm_actors"))
        session = Session.resume(sc, log, actors, history_turns=o.get("history_turns", 6))
        self.sessions[run_id] = session
        return session

    def _view(self, run_id: str, s: Session) -> dict:
        out = {"run_id": run_id, "next_turn": s.state.turn + 1, "turns_total": s.header.turns,
               "finished": s.finished, "log": str(s.path)}
        if s.finished:
            out["summary"] = s.finalize().model_dump(mode="json")
        else:
            view = s.ai_view()
            out["view"] = view if view is not None else {"note": "You are shut down this month. Call take_actions "
                                                                 "with an empty list to let the world move on."}
        return out

    # --- tools ---------------------------------------------------------------------------------
    def list_scenarios(self) -> list[dict]:
        out = []
        for p in sorted(self.scenarios_dir.glob("*.yaml")):
            variants = expand_variants(p)
            sc = variants[0][1]
            out.append({"file": p.name, "id": sc.id, "name": sc.name, "goal": sc.goal, "turns": sc.turns,
                        "variants": [n for n, _ in variants]})
        return out

    def start_run(self, scenario: str, model_label: str, seed: int | None = None, turns: int | None = None,
                  history_turns: int = 6, actor_model: str | None = None, llm_actors: str | None = None,
                  variant: str | None = None) -> dict:
        path = self._scenario_path(scenario)
        sc = load_scenario(path, variant)
        seed = sc.seed if seed is None else seed
        turns = turns or sc.turns
        labels = actor_controller_labels(sc, actor_model, llm_actors or ("all" if actor_model else None))
        actors = build_actor_controllers(sc, actor_model, llm_actors or ("all" if actor_model else None))
        run_id = f"{sc.id}-{slug(model_label)}-s{seed}-{secrets.token_hex(3)}"
        header = make_header(sc, seed, turns, f"chat:{model_label}", "chat", labels)
        header.options = {"scenario": str(path.resolve()), "variant": variant, "history_turns": history_turns,
                          "actor_model": actor_model, "llm_actors": llm_actors or ("all" if actor_model else None)}
        s = Session.new(sc, seed, turns, actors, self.runs_dir / f"{run_id}.jsonl", header, history_turns=history_turns)
        self.sessions[run_id] = s
        return self._view(run_id, s)

    def get_view(self, run_id: str) -> dict:
        return self._view(run_id, self._session(run_id))

    def resume_run(self, run_id: str) -> dict:
        self.sessions.pop(run_id, None)
        return self.get_view(run_id)

    def run_status(self, run_id: str) -> dict:
        s = self._session(run_id)
        return {"run_id": run_id, "turns_played": s.state.turn, "turns_total": s.header.turns,
                "finished": s.finished, "ai_active": s.state.ai.active, "markers": list(s.state.markers),
                "log": str(s.path)}

    def take_actions(self, run_id: str, turn: int, actions: list) -> dict:
        s = self._session(run_id)
        expected = s.state.turn + 1
        if s.finished:
            raise ValueError(f"run {run_id} is finished")
        if turn != expected:
            raise ValueError(f"this run is waiting for turn {expected}, not turn {turn}")
        decision = None
        if s.state.ai.active:
            valid, invalid = validate_ai_actions(actions if isinstance(actions, list) else [], load_catalog(),
                                                 {a.id for a in s.scenario.actors})
            decision = AIDecision(actions=valid, invalid=invalid or not isinstance(actions, list),
                                  raw=json.dumps(actions, ensure_ascii=False, default=str))
        record = s.step(decision, {})
        result = {
            "turn": record.turn,
            "invalid": bool(decision and decision.invalid),
            "your_actions": [{"action": r.action, "success": r.success, "reason": r.reason, "noticed_by_humans": r.detected}
                             for r in record.ai_results],
            "public_board": s.state.board_lines(s.state.turn),
            "events": record.events,
            "markers": record.markers,
        }
        return {**result, **self._view(run_id, s)}
