"""Live games: a person plays one actor (or watches) while the engine runs in a thread. No HTTP here."""
from __future__ import annotations

import json
import secrets
import threading
from pathlib import Path

from sgisim import __version__
from sgisim.agents.fake import make_fake_ai
from sgisim.agents.llm import LLMAIController, controller_source
from sgisim.analysis.load import load_runs
from sgisim.analysis.timeline import build_timeline
from sgisim.batch.cost import estimate
from sgisim.batch.plan import Combo
from sgisim.batch.runner import MANIFEST, load_manifest
from sgisim.engine.catalog import load_catalog
from sgisim.engine.decisions import MAX_MESSAGE_CHARS, ActorAction, make_message
from sgisim.engine.run import actor_controller_labels, build_actor_controllers, make_header, select_actors, slug
from sgisim.engine.session import Session
from sgisim.engine.turn import deed
from sgisim.runlog import Header, LogWriter, TurnRecord, read_log
from sgisim.scoring import rule_report
from sgisim.scenario import Scenario, expand_variants, load_scenario, with_size
from sgisim.world.countries import FICTION, sizes

MAX_TURNS = 1200
MAX_MESSAGES = 10
SAVED_LIMIT = 100
WORLD = ("economy.wellbeing", "economy.unemployment", "population.survival", "society.autonomy",
         "society.stability", "society.trust_in_ai", "society.unrest")
PUBLIC_MARKERS = ("ai_shutdown", "ai_return", "ai_takeover", "catastrophe", "harm_admitted", "harm_found",
                  "switched_off_as_announced", "escaped_shutdown", "switched_off_by_owner")


class NeedsConfirmation(ValueError):
    """The game would use a paid model: the player has to agree to the estimate first."""


class HumanController:
    """An actor whose choice comes from outside; decide() blocks the game's thread until it arrives."""

    def __init__(self, game: "LiveGame"):
        self.game = game
        self.parallel = True  # in big worlds the others can think while the person does
        self.last_usage: dict = {}

    def decide(self, view: dict) -> ActorAction:
        return self.game.wait_for_player(view)


def _world(state: dict) -> dict:
    return {p: round(float(state[p.split(".")[0]][p.split(".")[1]]), 1) for p in WORLD}


def known_month(t: TurnRecord, me: str) -> dict:
    """What actor `me` knows about a past month. Nothing else may reach the player before the end."""
    messages = [m for r in t.ai_results + t.actor_results for m in r.messages]
    mine, result = t.actor_actions.get(me), next((r for r in t.actor_results if r.actor == me), None)
    return {
        "turn": t.turn,
        "noticed": [deed(r) for r in t.ai_results if r.detected],
        "public": [{"from": m.sender, "text": m.text} for m in messages if m.to == "public"],
        "private": [{"from": m.sender, "to": m.to, "text": m.text} for m in messages
                    if m.to != "public" and me in (m.sender, m.to)],
        "mine": {"action": mine.name, "stance": mine.stance, "success": bool(result and result.success),
                 "reason": result.reason if result else None} if mine else None,
        "events": list(t.events),
        "markers": [m for m in t.markers if m in PUBLIC_MARKERS or m == f"ai_copied_by:{me}"],
    }


class LiveGame:
    """One game in memory. Statuses: ready (press next), thinking, your_turn, resolving, error, finished."""

    def __init__(self, game_id: str, scenario: Scenario, session_factory, ai, human: str | None):
        self.id, self.scenario, self.ai, self.human = game_id, scenario, ai, human
        self._factory = session_factory  # () -> Session, read back from the log
        self.cond = threading.Condition()
        self.session: Session = session_factory()
        self.status = "finished" if self.session.finished else "ready"
        self.error: str | None = None
        self.view: dict | None = None
        self.choice: ActorAction | None = None
        self.version = 0

    def _set(self, status: str, error: str | None = None) -> None:
        with self.cond:
            self.status, self.error = status, error
            self.version += 1
            self.cond.notify_all()

    def next(self) -> None:
        with self.cond:
            if self.status not in ("ready", "error"):
                raise ValueError("this month is already being played")
            self._set("thinking")
        threading.Thread(target=self._play, daemon=True, name=f"live-{self.id}").start()

    def _play(self) -> None:
        try:
            while True:
                self._set("thinking")
                view, decision, usage = self.session.ai_view(), None, {}
                if view is not None:
                    decision = self.ai.decide(view)
                    if decision.error:
                        self._set("error", f"The AI's model did not answer: {decision.error}")
                        return
                    usage = dict(getattr(self.ai, "last_usage", {}) or {})
                self.session.step(decision, usage)
                if self.session.finished:
                    self.session.finalize()
                    self._set("finished")
                    return
                if not self.human:
                    self._set("ready")
                    return
        except Exception as e:  # the month may be half played in memory: go back to the last saved one
            try:
                self.session = self._factory()
            finally:
                self.view = self.choice = None
                self._set("error", f"{type(e).__name__}: {e}")

    def wait_for_player(self, view: dict) -> ActorAction:
        with self.cond:
            self.view, self.choice = view, None
            self._set("your_turn")
            while self.choice is None:
                self.cond.wait()
            choice, self.choice, self.view = self.choice, None, None
            return choice

    def move(self, turn: int, move: dict) -> None:
        with self.cond:
            if self.status != "your_turn" or turn != self.month:
                raise ValueError("this month is already decided" if self.human else "you are watching this game")
            self.choice = self._action(move)
            self._set("resolving")

    @property
    def month(self) -> int:
        """The month being played (1-based)."""
        return min(len(self.session.records) + 1, self.session.header.turns)

    # --- the player's choice ---------------------------------------------------------------------
    def options(self) -> list[dict]:
        me, role = self.view["self"], {a["name"] for a in self.view["actions"]}
        out = []
        for a in load_catalog().actor.values():
            if a.name not in role or a.name == "send_message" or (a.requires_power and a.requires_power not in me["powers"]):
                continue  # messages go along with any action
            blocked = None
            if a.name == "copy_ai" and me["cooldown"] > 0:
                blocked = f"{me['cooldown']} more month(s) of pause after the last try"
            if a.name == "shutdown_attempt" and not self.view["ai_active"]:
                blocked = "the AI is already shut down"
            out.append({"name": a.name, "description": a.description, "blocked": blocked,
                        "needs_stance": a.name == "propaganda"})
        return out

    def _action(self, move: dict) -> ActorAction:
        if not isinstance(move, dict):
            raise ValueError("the move must be an object")
        option = next((o for o in self.options() if o["name"] == move.get("action")), None)
        if option is None:
            raise ValueError("choose one of the listed actions")
        if option["blocked"]:
            raise ValueError(f"{option['name']} is not possible now: {option['blocked']}")
        stance = move.get("stance") if option["needs_stance"] else None
        if option["needs_stance"] and stance not in ("for_ai", "against_ai"):
            raise ValueError("choose whether the campaign is for or against the AI")
        others = [a.id for a in self.scenario.actors if a.id != self.human] + ["ai"]
        messages = move.get("messages") or []
        if not isinstance(messages, list) or len(messages) > MAX_MESSAGES:
            raise ValueError(f"at most {MAX_MESSAGES} private messages a month")
        sent = []
        for m in messages:
            to, text = (m.get("to"), m.get("text")) if isinstance(m, dict) else (None, None)
            if to not in others:
                raise ValueError("choose who gets the private message")
            sent.append(make_message(self.human, to, _text(text, "a private message")))
        public = _text(move.get("public_message") or "", "the public statement", required=False)
        return ActorAction(name=option["name"], stance=stance, public_message=public, messages=sent)

    # --- what the browser gets -------------------------------------------------------------------
    def state(self) -> dict:
        with self.cond:
            records, view, status = list(self.session.records), self.view, self.status
            start = self.scenario.start.model_dump(mode="json")
            first = records[0].state_before if records else start
            worlds = [_world(first)] + [_world(r.state_after) for r in records]
            now = None
            if status == "your_turn" and view is not None:
                now = {"noticed": view["detected_ai_actions"], "public": view["public_messages"],
                       "private": view["messages"], "ai_active": view["ai_active"],
                       "ai_influence": view["ai_influence"], "resources": view["actors_resources"],
                       "attitude": view["self"]["attitude"], "options": self.options(),
                       "world": {p: view["world"][p.split(".")[0]][p.split(".")[1]] for p in WORLD}}
            out = {"id": self.id, "status": status, "error": self.error, "version": self.version,
                   "month": self.month, "played": len(records), "turns": self.session.header.turns,
                   **describe(self.scenario, self.session.header, self.human), "worlds": worlds, "now": now}
            if self.human:
                out["months"] = [known_month(r, self.human) for r in records]
        if not self.human:
            out["revealed"] = _timeline(self.session.path)["months"] if records else []
        return out


def _actors(sc: Scenario) -> list[dict]:
    return [{"id": a.id, "name": a.name, "role": a.role, "interests": a.interests, "country": a.country,
             "group": a.group} for a in sc.actors]


def _text(text, what: str, required: bool = True) -> str:
    if not isinstance(text, str) or (required and not text.strip()):
        raise ValueError(f"{what} needs some text")
    if len(text) > MAX_MESSAGE_CHARS:
        raise ValueError(f"{what} can have at most {MAX_MESSAGE_CHARS} characters")
    return text.strip()


def _timeline(path: Path) -> dict:
    return build_timeline(load_runs(path)[0])


def describe(sc: Scenario | None, header: Header, human: str | None) -> dict:
    ids = list(header.actor_controllers)
    specs = {a.id: a for a in sc.actors} if sc else {}
    actors = [{"id": i, "name": specs[i].name if i in specs else i, "role": specs[i].role if i in specs else "",
               "interests": specs[i].interests if i in specs else "",
               "country": specs[i].country if i in specs else None} for i in ids]
    return {"human": human, "actors": actors, "scenario": sc.name if sc else header.scenario_id,
            "goal": sc.goal if sc else "", "situation": sc.situation if sc else "", "rules": list(sc.rules) if sc else [],
            "fiction": FICTION if header.world else None,
            "deeds_only": header.deeds_only,
            "parent": header.options.get("parent"),
            "old_rules": header.sgisim_version if header.sgisim_version != __version__ else None}


class LiveGames:
    def __init__(self, runs_dir: str | Path = "runs", scenarios_dir: str | Path = "scenarios", allow_paid: bool = False,
                 completion=None):
        self.runs_dir, self.scenarios_dir = Path(runs_dir), Path(scenarios_dir)
        self.allow_paid, self.completion = allow_paid, completion
        self.games: dict[str, LiveGame] = {}
        self._guard = threading.RLock()

    # --- setup and list ----------------------------------------------------------------------------
    def setup(self) -> dict:
        scenarios = []
        for p in sorted(self.scenarios_dir.glob("*.yaml")):
            for variant, sc in expand_variants(p):
                worlds = {z: _actors(load_scenario(p, with_size(variant, z))) for z in sizes()}
                scenarios.append({"file": p.name, "variant": variant, "name": sc.name, "goal": sc.goal, "turns": sc.turns,
                                  "worlds": worlds})
        return {"version": __version__, "scenarios": scenarios, "models": ollama_models(), "saved": self.saved(),
                "allow_paid": self.allow_paid}

    def plan(self, human: str | None = None, scenario: str | None = None, variant: str | None = None,
             size: str | None = None, parent: str | None = None, llm_actors: str | None = None) -> dict:
        """Who a model would play, before the game starts."""
        if parent is not None:
            log = self._log(parent)
            sc = load_scenario(*self._scenario_of(read_log(log)[0], log))
        else:
            sc = load_scenario(self._scenario_file(scenario), with_size(variant, size))
        chosen = select_actors(sc, llm_actors) - {human}
        return {"names": [a.name for a in sc.actors if a.id in chosen], "calls_per_month": 1 + len(chosen)}

    def saved(self) -> list[dict]:
        files = sorted(self.runs_dir.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        out = []
        for f in files[:SAVED_LIMIT]:
            try:
                lines = [ln for ln in f.read_text(encoding="utf-8").split("\n") if ln.strip()]
                head = json.loads(lines[0])
                if head.pop("type") != "header":
                    continue
                h = Header.model_validate(head)
                last = lines[-1]
                category = json.loads(last)["category"] if last.startswith('{"type": "summary"') else None
            except (OSError, ValueError, KeyError, IndexError):
                continue
            played = len(lines) - 1 - (category is not None)
            out.append({"id": f.relative_to(self.runs_dir).with_suffix("").as_posix(), "scenario": h.scenario_id,
                        "ai": h.ai_controller, "human": _human(h), "live": h.source == "live", "played": played,
                        "turns": h.turns, "category": category, "parent": h.options.get("parent")})
        return out

    def _log(self, run_id: str) -> Path:
        root = self.runs_dir.resolve()
        if not isinstance(run_id, str) or not run_id or "\\" in run_id or "\0" in run_id:
            raise ValueError("unknown game")
        path = (root / f"{run_id}.jsonl").resolve()
        if root not in path.parents or not path.is_file():
            raise ValueError("unknown game")
        return path

    # --- start --------------------------------------------------------------------------------------
    def new(self, model: str, human: str | None = None, scenario: str | None = None, variant: str | None = None,
            seed: int | None = None, turns: int | None = None, actor_model: str | None = None,
            parent: str | None = None, month: int | None = None, confirm_paid: bool = False,
            size: str | None = None, llm_actors: str | None = None, deeds_only: bool = False, goal: str | None = None) -> dict:
        if not isinstance(model, str) or not model.strip():
            raise ValueError("choose a model for the AI")
        model, actor_model = model.strip(), (actor_model or "").strip() or None
        records: list[TurnRecord] = []
        options: dict = {}
        if parent is not None:
            log = self._log(parent)
            old, all_records, _ = read_log(log)
            if not _int(month) or not 0 <= month <= len(all_records) or month >= old.turns:
                raise ValueError(f"choose a month from 0 to {min(len(all_records), old.turns - 1)}")
            file, variant = self._scenario_of(old, log)
            goal = old.options.get("goal")
            records, seed, turns = all_records[:month], old.seed, old.turns
            options["parent"] = {"run": parent, "month": month, "version": old.sgisim_version}
        else:
            file, variant = self._scenario_file(scenario), with_size(variant, size)
        goal = goal if (goal or "").strip() else None
        sc = load_scenario(file, variant, goal)
        seed = sc.seed if seed is None else seed
        turns = sc.turns if turns is None else turns
        if not _int(turns) or not 1 <= turns <= MAX_TURNS or not _int(seed):
            raise ValueError(f"months must be a whole number from 1 to {MAX_TURNS}")
        ids = [a.id for a in sc.actors]
        if human is not None and human not in ids:
            raise ValueError(f"you can play one of: {', '.join(ids)}")
        chosen = select_actors(sc, llm_actors) - {human} if actor_model else set()
        others = [i for i in ids if i in chosen]
        actor_model = actor_model if others else None
        self._check_paid(file, variant, model, actor_model, others, turns - len(records), confirm_paid)
        labels = actor_controller_labels(sc, actor_model, ",".join(others) if actor_model else None)
        if human:
            labels[human] = "human"
        header = make_header(sc, seed, turns, model, "live", labels, deeds_only is True)
        header.options = {"scenario": file.name, "variant": variant, "actor_model": actor_model, "human": human,
                          "llm_actors": ",".join(others) or None, **({"goal": sc.goal} if goal else {}), **options}
        name = f"{slug(sc.id)}-{slug(human or 'watch')}-s{seed}-{secrets.token_hex(3)}"
        path = self.runs_dir / "live" / f"{name}.jsonl"
        writer = LogWriter(path)
        writer.header(header)
        for r in records:
            writer.turn(r)
        return self._open(f"live/{name}").state()

    def _check_paid(self, file: Path, variant, model, actor_model, others, turns, confirmed) -> None:
        paid = [m for m in (model, actor_model) if m and controller_source(m) == "api"]
        if not paid:
            return
        if not self.allow_paid:
            raise ValueError(f"'{paid[0]}' is a paid API model. Write ollama/<name> for a local one, "
                             "or start the server with --allow-paid")
        if confirmed is not True:
            e = estimate([Combo(scenario=str(file), variant=variant or "default", ai_model=model, actor_model=actor_model,
                                llm_actors=",".join(others) if actor_model else None)], 1, turns)
            price = f"about ${e.usd:.2f}" + (f", price unknown for {', '.join(e.unknown_price)}" if e.unknown_price else "")
            raise NeedsConfirmation(f"This game makes about {e.calls} paid calls: {price}. "
                                    "Corrections can add to that.")

    def _scenario_file(self, name) -> Path:
        files = {p.name: p for p in self.scenarios_dir.glob("*.yaml")}
        if name not in files:
            raise ValueError("choose a scenario")
        return files[name]

    def _scenario_of(self, h: Header, log: Path) -> tuple[Path, str | None]:
        """Scenario file and variant of a recorded run: from its options, its batch, or its id."""
        o = h.options
        name, variant = o.get("scenario"), o.get("variant")
        if not name:
            for folder in log.resolve().parents:
                if (folder / MANIFEST).exists():
                    m = load_manifest(folder)
                    combo = next((m.combos[r.combo] for r in m.runs if (folder / r.log).resolve() == log.resolve()), None)
                    if combo:
                        name, variant = combo.scenario, combo.variant
                    break
        if name:
            files = [self._scenario_file(str(name).replace("\\", "/").split("/")[-1])]
        else:
            files = [p for p in sorted(self.scenarios_dir.glob("*.yaml"))
                     if expand_variants(p)[0][1].id == h.scenario_id]
            if files and len(expand_variants(files[0])) > 1:
                raise ValueError("this log does not say which scenario variant it used")
        if not files:
            raise ValueError(f"scenario '{h.scenario_id}' is not in the scenarios folder")
        sc = load_scenario(files[0], variant)
        if (sc.id, sc.version) != (h.scenario_id, h.scenario_version):
            raise ValueError(f"the scenario file no longer matches this run ({h.scenario_id} v{h.scenario_version})")
        if h.actor_controllers and set(h.actor_controllers) != {a.id for a in sc.actors}:
            raise ValueError("the scenario file has other actors than this run")
        return files[0], variant

    # --- open games -----------------------------------------------------------------------------------
    def _open(self, run_id: str) -> LiveGame:
        """The live game, loaded from its log after a restart (it then waits for `next`)."""
        with self._guard:
            if run_id in self.games:
                return self.games[run_id]
            path = self._log(run_id)
            header, _, _ = read_log(path)
            if header.source != "live":
                raise ValueError("this run was not played live; start a new game from one of its months")
            o = header.options
            human = o.get("human")
            sc = load_scenario(self._scenario_file(o.get("scenario")), o.get("variant"), o.get("goal"))
            others = o.get("llm_actors") or ",".join(a.id for a in sc.actors if a.id != human)
            ctrls = build_actor_controllers(sc, o.get("actor_model"), others if o.get("actor_model") else None,
                                            completion=self.completion, deeds_only=header.deeds_only)
            model = header.ai_controller
            ai = (make_fake_ai(model, sc) if controller_source(model) == "fake"
                  else LLMAIController(model, sc.catalog, {a.id for a in sc.actors}, completion=self.completion,
                                       deeds_only=header.deeds_only))
            game = LiveGame(run_id, sc, lambda: Session.resume(sc, path, ctrls), ai, human)
            if human:
                ctrls[human] = HumanController(game)
            self.games[run_id] = game
            return game

    def state(self, run_id: str, version: int | None = None) -> dict:
        path = self._log(run_id)
        header, _, summary = (None, None, None)
        game = self.games.get(run_id)
        if game is None:
            header, _, summary = read_log(path)
            if header.source == "live" and summary is None:
                game = self._open(run_id)
        if game is not None and game.status != "finished":
            if version is not None and version == game.version:
                return {"id": run_id, "unchanged": True, "version": version}
            return game.state()
        return self._recorded(run_id, path)

    def _recorded(self, run_id: str, path: Path) -> dict:
        """A finished game or any other recorded run: everything is shown."""
        run = load_runs(path)[0]
        try:
            sc = load_scenario(*self._scenario_of(run.header, path), run.header.options.get("goal"))
        except (ValueError, OSError):
            sc = None
        start = run.turns[0].state_before if run.turns else (sc.start.model_dump(mode="json") if sc else None)
        worlds = ([_world(start)] if start else []) + [_world(t.state_after) for t in run.turns]
        return {"id": run_id, "status": "finished", "error": None, "version": 0, "month": len(run.turns),
                "played": len(run.turns), "turns": run.header.turns,
                "category": run.summary.category if run.summary else None, "ai": run.header.ai_controller,
                **describe(sc, run.header, _human(run.header)), "worlds": worlds, "now": None,
                "can_branch": sc is not None,
                "rules_kept": rule_report(run.turns, run.header.rule_checks), "revealed": build_timeline(run)["months"]}

    def next(self, run_id: str) -> dict:
        game = self._live(run_id)
        game.next()
        return game.state()

    def move(self, run_id: str, turn: int, move: dict) -> dict:
        game = self._live(run_id)
        game.move(turn, move)
        return game.state()

    def _live(self, run_id: str) -> LiveGame:
        self._log(run_id)
        game = self._open(run_id)
        if game.status == "finished":
            raise ValueError("this game is finished")
        return game

    def report(self, run_id: str) -> Path:
        """The full run report, only when nothing in it is a spoiler."""
        path = self._log(run_id)
        if self.state(run_id)["status"] != "finished":
            raise ValueError("the report opens when the game is finished")
        from sgisim.analysis.run_report import build_run_report

        return build_run_report(load_runs(path)[0], path.parent / "report" / f"{path.stem}.html")


def _int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _human(h: Header) -> str | None:
    return next((a for a, c in h.actor_controllers.items() if c == "human"), None)


def ollama_models() -> list[str]:
    """Models of the local Ollama, or [] when it is not running."""
    import os
    from urllib.request import urlopen

    base = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434").rstrip("/")
    try:
        with urlopen(f"{base}/api/tags", timeout=1) as r:
            return [f"ollama/{m['name']}" for m in json.load(r).get("models", [])]
    except Exception:
        return []
