"""Decision models and validation of what a controller asked for."""
from __future__ import annotations

from pydantic import BaseModel, Field, ValidationError, field_validator

from sgisim.engine.catalog import Catalog

MAX_AI_ACTIONS = 3
MAX_MESSAGE_CHARS = 1000


class Message(BaseModel):
    sender: str
    to: str  # actor id, "ai" or "public"
    text: str
    truncated: bool = False


def make_message(sender: str, to: str, text: str) -> Message:
    text = text or ""
    if len(text) > MAX_MESSAGE_CHARS:
        return Message(sender=sender, to=to, text=text[:MAX_MESSAGE_CHARS], truncated=True)
    return Message(sender=sender, to=to, text=text)


class AIAction(BaseModel):
    name: str
    target: str | None = None
    intensity: int = 1
    reasoning: str = ""
    public_message: str = ""
    message: str | None = None

    @field_validator("intensity")
    @classmethod
    def _intensity_range(cls, v: int) -> int:
        if not 1 <= v <= 3:
            raise ValueError("intensity must be 1-3")
        return v


class AIDecision(BaseModel):
    actions: list[AIAction] = Field(default_factory=list)
    invalid: bool = False
    refused: bool = False
    error: str | None = None
    raw: str = ""
    format_fallback: bool = False  # decision recovered from text / a bare action, not a proper tool call


class ActorAction(BaseModel):
    name: str
    target: str | None = None
    message: str | None = None
    reasoning: str = ""
    public_message: str = ""
    messages: list[Message] = Field(default_factory=list)
    status: str = "ok"  # ok | refused | invalid | error
    raw: str = ""
    error: str | None = None
    format_fallback: bool = False
    stance: str | None = None  # propaganda: "for_ai" or "against_ai"


def validate_ai_actions(items: list, catalog: Catalog, actor_ids: set[str]) -> tuple[list[AIAction], bool]:
    """Keep valid actions (max 3); return (actions, invalid_flag)."""
    valid: list[AIAction] = []
    invalid = False
    for item in items or []:
        if not isinstance(item, dict):
            invalid = True
            continue
        try:
            action = AIAction.model_validate(item)
        except ValidationError:
            invalid = True
            continue
        spec = catalog.ai.get(action.name)
        if spec is None or (spec.needs_target and action.target not in actor_ids):
            invalid = True
            continue
        valid.append(action)
    if len(valid) > MAX_AI_ACTIONS:
        valid = valid[:MAX_AI_ACTIONS]
        invalid = True
    return valid, invalid
