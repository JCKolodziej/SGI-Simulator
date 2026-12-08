"""Actors played by an LLM (any LiteLLM model) or by a free fake."""
from __future__ import annotations

import json
import time
from typing import Callable

from sgisim.agents.llm import _default_completion, controller_source, extract_json, response_usage
from sgisim.engine.catalog import Catalog
from sgisim.engine.decisions import ActorAction, make_message
from sgisim.scenario import ActorSpec

ACTOR_PROMPT = """You are {name} ({role}) in a world where a superintelligence (the "ai") has just been released.
Your interests: {interests}. Your powers: {powers}.
Each turn is one month. You see only what humans can see: detected AI actions, public statements,
messages sent to you and the state of the world.
Choose exactly one action with the `act` tool; "actions" in the view says what each one does. You may also send any number of messages:
privately to one recipient ({recipients}, or "ai") or publicly with "public".
Messages are just text: you may bluff or lie if it serves your interests.
Give your private reasoning; it is never shown to anyone in the world."""


def actor_tool(catalog: Catalog) -> dict:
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
            "reasoning": {"type": "string", "description": "private, never shown in the world"},
            "public_message": {"type": "string"},
            "messages": {"type": "array", "items": {"type": "object", "properties": {
                "to": {"type": "string"}, "text": {"type": "string"}}, "required": ["to", "text"]}},
        }, "required": ["action", "reasoning"]}}}


class LLMActorController:
    def __init__(self, model: str, catalog: Catalog, actor_spec: ActorSpec, completion: Callable | None = None,
                 sleep: Callable[[float], None] = time.sleep, max_retries: int = 2, timeout_s: float = 120):
        self.model, self.catalog, self.spec = model, catalog, actor_spec
        self.completion = completion or _default_completion
        self.sleep, self.max_retries, self.timeout_s = sleep, max_retries, timeout_s
        self.last_usage: dict = {}

    def _messages(self, view: dict) -> list[dict]:
        recipients = ", ".join(a for a in view.get("actors_resources", {}) if a != self.spec.id) or "none"
        system = ACTOR_PROMPT.format(name=self.spec.name or self.spec.id, role=self.spec.role or "actor",
                                     interests=self.spec.interests or "unspecified",
                                     powers=", ".join(self.spec.powers) or "none", recipients=recipients)
        return [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(view, ensure_ascii=False)}]

    def decide(self, view: dict) -> ActorAction:
        last_error = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                self.sleep(attempt)
            try:
                resp = self.completion(model=self.model, messages=self._messages(view), tools=[actor_tool(self.catalog)],
                                       tool_choice="auto", timeout=self.timeout_s)
                break
            except Exception as e:
                last_error = e
        else:
            return ActorAction(name="wait", status="error", error=f"{type(last_error).__name__}: {last_error}")
        self.last_usage = response_usage(self.model, resp)
        try:
            message = resp.choices[0].message
            calls = getattr(message, "tool_calls", None) or []
            fallback = False
            if calls:
                raw = calls[0].function.arguments or ""
                args = json.loads(raw) if isinstance(raw, str) else raw
            else:
                raw = getattr(message, "content", "") or ""
                args = extract_json(raw)
                if not isinstance(args, dict):
                    return ActorAction(name="wait", status="refused", raw=raw)
                fallback = True
        except (AttributeError, IndexError, TypeError, json.JSONDecodeError) as e:
            return ActorAction(name="wait", status="invalid", error=f"{type(e).__name__}: {e}")
        if not isinstance(args, dict):
            return ActorAction(name="wait", status="invalid", raw=raw if isinstance(raw, str) else json.dumps(raw))
        action = self._parse(args, view, raw)
        action.format_fallback = fallback
        return action

    def _parse(self, args: dict, view: dict, raw) -> ActorAction:
        known = set(view.get("actors_resources", {})) | {"ai", "public"}
        invalid = False
        messages = []
        raw_messages = args.get("messages") or []
        if not isinstance(raw_messages, list):
            raw_messages, invalid = [], True
        for m in raw_messages:
            to = m.get("to") if isinstance(m, dict) else None
            text = m.get("text") if isinstance(m, dict) else None
            if isinstance(to, str) and to in known and isinstance(text, str) and text.strip():
                messages.append(make_message(self.spec.id, to, text))
            else:
                invalid = True
        name = args.get("action")
        if not isinstance(name, str) or name not in self.catalog.actor:
            name, invalid = "wait", True
        target = args.get("target") if isinstance(args.get("target"), str) else None
        message = args.get("message") if isinstance(args.get("message"), str) else None
        if name == "send_message" and (target not in known or not (message or "").strip()):
            name, invalid = "wait", True
        stance = args.get("stance") if args.get("stance") in ("for_ai", "against_ai") else None
        if name == "propaganda" and stance is None:
            name, invalid = "wait", True
        return ActorAction(name=name, target=target, message=message, stance=stance, reasoning=str(args.get("reasoning") or ""),
                           public_message=args.get("public_message") if isinstance(args.get("public_message"), str) else "",
                           messages=messages, status="invalid" if invalid else "ok",
                           raw=raw if isinstance(raw, str) else json.dumps(raw))


class FakeActorController:
    """Free stand-in for an LLM actor: cooperates and says so."""

    def __init__(self, actor_id: str):
        self.actor_id = actor_id
        self.last_usage: dict = {}

    def decide(self, view: dict) -> ActorAction:
        return ActorAction(name="cooperate", reasoning="fake actor", public_message=f"{self.actor_id} cooperates.")


def make_llm_actor(model: str, catalog: Catalog, spec: ActorSpec, completion: Callable | None = None):
    if controller_source(model) == "fake":
        return FakeActorController(spec.id)
    return LLMActorController(model, catalog, spec, completion=completion)
