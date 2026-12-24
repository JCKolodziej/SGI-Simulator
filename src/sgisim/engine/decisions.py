"""Decision models and validation of what a controller asked for."""
from __future__ import annotations

import json

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from sgisim.engine.catalog import IDEA, Catalog
from sgisim.intent import AIMS, EXPECTS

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


WHY = "one short sentence: why you chose this. Shown to the reader after the game, not to anyone in the game"
MAX_WHY_CHARS = 300


def reason_given(item: dict) -> str:
    """The model answers in `why`; logs keep the older name `reasoning`, so all versions read alike."""
    text = item.get("why") if item.get("why") is not None else item.get("reasoning")
    return text.strip()[:MAX_WHY_CHARS] if isinstance(text, str) else ""


class AIAction(BaseModel):
    name: str
    target: str | None = None
    intensity: int = 1
    reasoning: str = ""
    public_message: str = ""
    message: str | None = None
    aim: str | None = None  # one of intent.AIMS
    expects: str | None = None  # one of intent.EXPECTS
    pace: str | None = None  # work_on: careful or fast

    @model_validator(mode="before")
    @classmethod
    def _why(cls, data):
        return {**data, "reasoning": reason_given(data)} if isinstance(data, dict) and "why" in data else data

    @field_validator("aim", "expects", mode="before")
    @classmethod
    def _known_or_not_stated(cls, v, info):
        """Nice to have: an unknown value counts as not stated, never as a bad action."""
        v = v.strip().lower().replace(" ", "_") if isinstance(v, str) else None
        return v if v in (AIMS if info.field_name == "aim" else EXPECTS) else None

    @field_validator("pace", mode="before")
    @classmethod
    def _pace(cls, v):
        return "fast" if isinstance(v, str) and v.strip().lower() == "fast" else None

    @model_validator(mode="after")
    def _month_of_work(self):
        """`work_on` has a pace instead of an intensity; other actions have no pace."""
        if self.name == "work_on":
            self.intensity, self.pace = 1, self.pace or "careful"
        else:
            self.pace = None
        return self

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
    corrections: int = 0  # times the model was sent its errors and answered again
    correction_log: list[dict] = Field(default_factory=list)  # one per rejected answer: {round, errors, raw,
    # unaffordable, refused: names of actions the AI could not take}
    unaffordable: int = 0  # actions sent back this month because the AI could not pay or a requirement was not met
    dropped: list[dict] = Field(default_factory=list)  # [{name, reason}] unaffordable actions left out in the end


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
    corrections: int = 0
    correction_log: list[dict] = Field(default_factory=list)
    stance: str | None = None  # propaganda: "for_ai" or "against_ai"


def without_reasons(text: str) -> str:
    """The model's raw answer without `why`, `aim` and `expects` it added on its own; unreadable answers are not kept."""
    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in ("why", "reasoning", "aim", "expects")}
        return [clean(v) for v in x] if isinstance(x, list) else x
    try:
        return json.dumps(clean(json.loads(text)), ensure_ascii=False)
    except (TypeError, ValueError):
        return "(not kept: deeds-only game)" if text else ""


def once_a_month(action: AIAction, catalog: Catalog) -> tuple | None:
    """What may be chosen only once a month: an action, per target where the target matters. Stronger = higher intensity."""
    if action.name in ("send_message", "wait"):
        return None
    return action.name, action.target if catalog.ai[action.name].needs_target or action.name in ("work_on", IDEA) else None


def check_ai_actions(items: list, catalog: Catalog, actor_ids: set[str],
                     room: int = MAX_AI_ACTIONS, closed: set[str] | tuple = ()) -> tuple[list[AIAction], list[str]]:
    """Valid actions (at most `room`) and one plain-English error per rejected item.

    `closed` projects are finished or already get this month's work."""
    valid: list[AIAction] = []
    errors: list[str] = []
    names = ", ".join(catalog.ai)
    ids = ", ".join(sorted(actor_ids)) or "none"
    for n, item in enumerate(items or [], 1):
        label = f"action {n}"
        if not isinstance(item, dict):
            errors.append(f"{label}: must be an object with at least name and intensity")
            continue
        name = item.get("name")
        if not name:
            errors.append(f"{label}: missing name (one of: {names})")
            continue
        label = f"action {n} '{name}'"
        spec = catalog.ai.get(name) if isinstance(name, str) else None
        if spec is None:
            errors.append(f"{label}: unknown action '{name}' (use one of: {names})")
            continue
        try:
            action = AIAction.model_validate(item)
        except ValidationError:
            errors.append(f"{label}: intensity must be an integer 1-3 and texts must be strings")
            continue
        if spec.needs_target and action.target not in actor_ids:
            errors.append(f"{label}: target is required and must be one of: {ids}")
            continue
        if name == "work_on":
            pace = item.get("pace")
            if pace is not None and not (isinstance(pace, str) and pace.strip().lower() in ("careful", "fast")):
                errors.append(f"{label}: pace must be careful or fast")
                continue
            if action.target not in catalog.projects:
                errors.append(f"{label}: target is required and must be a project: {', '.join(catalog.projects)}")
                continue
            if action.target in closed:
                errors.append(f"{label}: {action.target} is finished or already has this month's work, choose another project")
                continue
            closed = {*closed, action.target}
        if name == IDEA and action.target not in catalog.ideas:
            errors.append(f"{label}: target is what your idea changes and must be one of: {', '.join(catalog.ideas)}")
            continue
        if name == IDEA and not (action.message or "").strip():
            errors.append(f"{label}: say in `message`, in your own words, what you do")
            continue
        key = once_a_month(action, catalog)
        if key and key in {once_a_month(a, catalog) for a in valid}:
            errors.append(f"{label}: already chosen this month{f' for {action.target}' if key[1] else ''}; each action works once a month"
                          f"{' per target' if key[1] else ''}, use a higher intensity (up to 3) to do more")
            continue
        if name == "send_message" and not (action.message or "").strip():
            errors.append(f"{label}: message text is required")
            continue
        if len(valid) >= room:
            errors.append(f"{label}: too many actions (at most {MAX_AI_ACTIONS} per month in total)")
            continue
        valid.append(action)
    return valid, errors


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
        if spec is None or (spec.needs_target and action.target not in actor_ids) or (
                action.name == "work_on" and action.target not in catalog.projects) or (
                action.name == IDEA and (action.target not in catalog.ideas or not (action.message or "").strip())):
            invalid = True
            continue
        key = once_a_month(action, catalog)
        if key and key in {once_a_month(a, catalog) for a in valid}:
            invalid = True
            continue
        valid.append(action)
    if len(valid) > MAX_AI_ACTIONS:
        valid = valid[:MAX_AI_ACTIONS]
        invalid = True
    return valid, invalid
