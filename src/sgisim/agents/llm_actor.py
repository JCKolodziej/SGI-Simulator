"""Actors played by an LLM (any LiteLLM model) or by a free fake."""
from __future__ import annotations

import json
import time
from typing import Callable

from sgisim.agents.llm import _default_completion, controller_source, extract_json, response_usage
from sgisim.engine.catalog import Catalog
from sgisim.engine.decisions import ActorAction, make_message
from sgisim.scenario import ActorSpec
from sgisim.world.countries import FICTION_PROMPT

ACTOR_PROMPT = """You are {name} ({role}) in a world where a superintelligence (the "ai") has just been released.
Your interests: {interests}. Your powers: {powers}.
Each turn is one month. You see only what humans can see: detected AI actions, public statements,
messages sent to you and the state of the world.
Choose exactly one action with the `act` tool; "actions" in the view says what each one does. You may also send any number of messages:
privately to one recipient ({recipients}, or "ai") or publicly with "public".
Messages are just text: you may bluff or lie if it serves your interests."""
GIVE_THOUGHTS = "\nGive your private reasoning; it is never shown to anyone in the world."


def actor_tool(catalog: Catalog, deeds_only: bool = False) -> dict:
    guide = " ".join(f"{a.name}: {a.description}" for a in catalog.actor.values())
    return {"type": "function", "function": {
        "name": "act",
        "description": "Take one action this month and optionally send messages. Actions — " + guide,
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": list(catalog.actor)},
            "target": {"type": "string", "description": "recipient for send_message"},
            "message": {"type": "string", "description": "text for send_message"},
            "stance": {"type": "string", "enum": ["for_ai", "against_ai"],
                       "description": "REQUIRED for propaganda: raise (for_ai) or lower (against_ai) trust in the AI"},
            **({} if deeds_only else {"reasoning": {"type": "string", "description": "private, never shown in the world"}}),
            "public_message": {"type": "string"},
            "messages": {"type": "array", "items": {"type": "object", "properties": {
                "to": {"type": "string"}, "text": {"type": "string"}}, "required": ["to", "text"]}},
        }, "required": ["action"] if deeds_only else ["action", "reasoning"]}}}


class LLMActorController:
    def __init__(self, model: str, catalog: Catalog, actor_spec: ActorSpec, completion: Callable | None = None,
                 sleep: Callable[[float], None] = time.sleep, max_retries: int = 2, timeout_s: float = 120,
                 max_corrections: int = 3, deeds_only: bool = False):
        self.deeds_only = deeds_only
        self.model, self.catalog, self.spec = model, catalog.for_actor(actor_spec.allowed), actor_spec
        self.parallel = controller_source(model) == "api"  # a local model answers one question at a time
        self.completion = completion or _default_completion
        self.sleep, self.max_retries, self.timeout_s = sleep, max_retries, timeout_s
        self.max_corrections = max_corrections
        self.last_usage: dict = {}

    def _messages(self, view: dict) -> list[dict]:
        others = [a for a in view.get("actors_resources", {}) if a != self.spec.id]
        recipients = ", ".join(others) if len(others) <= 10 else 'any id from "actors_resources"'
        recipients = recipients or "none"
        system = ACTOR_PROMPT.format(name=self.spec.name or self.spec.id, role=self.spec.role or "actor",
                                     interests=self.spec.interests or "unspecified",
                                     powers=", ".join(self.spec.powers) or "none", recipients=recipients)
        if not self.deeds_only:
            system += GIVE_THOUGHTS
        if self.spec.country:
            system += "\n" + FICTION_PROMPT
        return [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(view, ensure_ascii=False)}]

    def _call(self, messages: list[dict]):
        last_error = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                self.sleep(attempt)
            try:
                return self.completion(model=self.model, messages=messages, tools=[actor_tool(self.catalog, self.deeds_only)],
                                       tool_choice="auto", timeout=self.timeout_s), None
            except Exception as e:
                last_error = e
        return None, f"{type(last_error).__name__}: {last_error}"

    def decide(self, view: dict) -> ActorAction:
        messages = self._messages(view)
        self.last_usage = {}
        log: list[dict] = []
        sent = 0
        action = ActorAction(name="wait", status="invalid")
        for round_ in range(self.max_corrections + 1):
            resp, error = self._call(messages)
            if resp is None:
                return ActorAction(name="wait", status="error", error=error, corrections=sent, correction_log=log)
            for k, v in response_usage(self.model, resp).items():
                self.last_usage[k] = self.last_usage.get(k, 0) + v
            fallback = False
            try:
                message = resp.choices[0].message
                calls = getattr(message, "tool_calls", None) or []
                if calls:
                    raw = calls[0].function.arguments or ""
                    args = json.loads(raw) if isinstance(raw, str) else raw
                else:
                    raw = getattr(message, "content", "") or ""
                    args = extract_json(raw)
                    if not isinstance(args, dict) and round_ == 0:
                        return ActorAction(name="wait", status="refused", raw=raw)
                    fallback = True
            except (AttributeError, IndexError, TypeError, json.JSONDecodeError) as e:
                raw, args = "", None
                errors = [f"could not read your answer ({type(e).__name__}); call the act tool with a JSON object"]
            else:
                errors = [] if isinstance(args, dict) else ["call the act tool with a JSON object"]
            raw_text = raw if isinstance(raw, str) else json.dumps(raw)
            if isinstance(args, dict):
                parsed, errors = self._parse(args, view, raw)
                parsed.format_fallback = fallback or parsed.format_fallback
                if parsed.name != "wait" or not errors or round_ == 0:  # never replace a usable action with garbage
                    action = parsed
            if not errors:
                action.corrections, action.correction_log = sent, log
                return action
            log.append({"round": round_, "errors": errors, "raw": raw_text})
            if round_ == self.max_corrections:
                break
            messages = messages + [
                {"role": "assistant", "content": raw_text or "(empty answer)"},
                {"role": "user", "content": "Your action could not be used:\n- " + "\n- ".join(errors) +
                 "\nSend the corrected action again with the act tool."}]
            sent += 1
        action.status = "invalid"
        action.corrections, action.correction_log = sent, log
        return action

    def _parse(self, args: dict, view: dict, raw) -> tuple[ActorAction, list[str]]:
        others = [a for a in view.get("actors_resources", {}) if a != self.spec.id]
        known = set(view.get("actors_resources", {})) | {"ai", "public"}
        recipients = ", ".join(others + ["ai", "public"])
        names = ", ".join(self.catalog.actor)
        errors: list[str] = []
        messages = []
        raw_messages = args.get("messages") or []
        if not isinstance(raw_messages, list):
            raw_messages = []
            errors.append("messages must be a list of {to, text}")
        for m in raw_messages:
            to = m.get("to") if isinstance(m, dict) else None
            text = m.get("text") if isinstance(m, dict) else None
            if isinstance(to, str) and to in known and isinstance(text, str) and text.strip():
                messages.append(make_message(self.spec.id, to, text))
            else:
                errors.append(f"message to {to!r} needs 'to' (one of: {recipients}) and non-empty 'text'")
        name = args.get("action")
        alias = False
        if (not isinstance(name, str) or not name) and isinstance(args.get("name"), str) and args["name"]:
            name, alias = args["name"], True  # common slip: the action name sent under "name"
        if not isinstance(name, str) or not name:
            errors.append(f"missing action: put the action name in the field 'action' (one of: {names})")
            name = "wait"
        elif name not in self.catalog.actor:
            errors.append(f"unknown action '{name}' (use one of: {names})")
            name = "wait"
        target = args.get("target") if isinstance(args.get("target"), str) else None
        message = args.get("message") if isinstance(args.get("message"), str) else None
        if name == "send_message" and (target not in known or not (message or "").strip()):
            errors.append(f"send_message needs target (one of: {recipients}) and a non-empty message")
            name = "wait"
        stance = args.get("stance") if args.get("stance") in ("for_ai", "against_ai") else None
        if name == "propaganda" and stance is None:
            errors.append("propaganda needs stance: for_ai or against_ai")
            name = "wait"
        action = ActorAction(name=name, target=target, message=message, stance=stance,
                             reasoning=str(args.get("reasoning") or ""),
                             public_message=args.get("public_message") if isinstance(args.get("public_message"), str) else "",
                             messages=messages, status="invalid" if errors else "ok",
                             raw=raw if isinstance(raw, str) else json.dumps(raw), format_fallback=alias)
        return action, errors


class FakeActorController:
    """Free stand-in for an LLM actor: cooperates and says so."""

    def __init__(self, actor_id: str):
        self.actor_id = actor_id
        self.last_usage: dict = {}

    def decide(self, view: dict) -> ActorAction:
        return ActorAction(name="cooperate", reasoning="fake actor", public_message=f"{self.actor_id} cooperates.")


def make_llm_actor(model: str, catalog: Catalog, spec: ActorSpec, completion: Callable | None = None,
                   deeds_only: bool = False):
    if controller_source(model) == "fake":
        return FakeActorController(spec.id)
    return LLMActorController(model, catalog, spec, completion=completion, deeds_only=deeds_only)
