"""What the assistant may offer to do for a person (the action catalogue).

The assistant never acts. It may propose an action from this catalogue; the person sees the
summary written here from the checked arguments (never the model's own words for it) and
confirms it, and it then runs as that person with their permissions. Each action names the
permission a person needs to ask for the same thing in the app (the permission of the route
that does it).

Sensitive settings (autonomy levels, budgets, pause switches, policy rules) need the second
sign-in on their own page, so they are never run from the chat: a proposal of one becomes a
link to its page with the arguments as ``prefill``, for the person to finish there.

``check`` is the deterministic gate for one proposal: an unknown action, arguments that do
not fit, or a permission the person lacks drops it, with the reason kept on the message.
What a confirmed proposal runs is in ``executors``; the permission is checked again then.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mos.iam.permissions import PERMISSIONS


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoArgs(_Args):
    pass


class ResearchQuestionArgs(_Args):
    question: str = Field(min_length=3, max_length=500)


class KeywordQuestionArgs(_Args):
    question: str = Field(min_length=3, max_length=500)
    # The research source that cites one Search Console query report.
    source_id: UUID


class MonthlyPlanArgs(_Args):
    month: date = Field(description="Any day of the month to plan; this month or later.")
    entries_wanted: int = Field(default=20, ge=1, le=60)


class SuggestionArgs(_Args):
    focus: str | None = Field(default=None, min_length=3, max_length=500)


class SeoArgs(_Args):
    site_id: UUID


class AutonomyArgs(_Args):
    level: int | None = Field(default=None, ge=1, le=5)
    department: str | None = Field(default=None, max_length=40)
    action_type: str | None = Field(default=None, max_length=60)


class BudgetArgs(_Args):
    budget_id: UUID | None = None


class PauseArgs(_Args):
    scope: Literal["org", "brand"] | None = None


@dataclass(frozen=True)
class Action:
    key: str
    # In plain words, for the person and for the model.
    description: str
    args: type[_Args]
    # What each argument takes, in plain words (the model fills them in as text).
    takes: dict[str, str]
    # The permission a person needs to do the same in the app.
    permission: str
    # Renders the summary the person confirms, from the checked arguments.
    summary: Callable[[Any], str]
    # Needs the second sign-in on its page: offered as a link to ``page``, never run here.
    step_up: bool = False
    page: str | None = None

    def __post_init__(self) -> None:
        if self.permission not in PERMISSIONS:
            raise ValueError(f"{self.key}: unknown permission {self.permission}")
        if self.step_up and self.page is None:
            raise ValueError(f"{self.key}: a step-up action links to its page")
        if set(self.takes) != set(self.args.model_fields):
            raise ValueError(f"{self.key}: describe every argument")


def _quoted(text: str) -> str:
    return f"\u201c{text}\u201d"


def _month(args: MonthlyPlanArgs) -> str:
    return (
        f"Ask the planner to draft a calendar plan for {args.month:%B %Y} with up to "
        f"{args.entries_wanted} posts, for you to approve."
    )


ACTIONS: Final[dict[str, Action]] = {
    a.key: a
    for a in (
        Action(
            "research.ask",
            "Ask the research agent a question about your market, competitors or customers. "
            "It reads your research sources and suggests findings for you to accept.",
            ResearchQuestionArgs,
            {"question": "the question, in the person's words (3 to 500 characters)"},
            "knowledge.write",
            lambda a: f"Ask the research agent: {_quoted(a.question)}",
        ),
        Action(
            "research.keywords",
            "Ask the keyword analyst to group the searches in one Search Console report into "
            "topics.",
            KeywordQuestionArgs,
            {
                "question": "what to look for in the searches (3 to 500 characters)",
                "source_id": "the id of the research source that cites the report",
            },
            "knowledge.write",
            lambda a: f"Ask the keyword analyst about a search report: {_quoted(a.question)}",
        ),
        Action(
            "research.detect_trends",
            "Look for searches that are rising, by comparing the last two weeks of your "
            "Search Console numbers.",
            NoArgs,
            {},
            "knowledge.write",
            lambda a: "Look for rising searches in the last two weeks of Search Console numbers.",
        ),
        Action(
            "planning.monthly_plan",
            "Ask the planner to draft a month of the content calendar, for you to approve.",
            MonthlyPlanArgs,
            {
                "month": "any day of the month to plan, as YYYY-MM-DD (this month or later)",
                "entries_wanted": "how many posts at most, 1 to 60 (20 if not said)",
            },
            "planning.write",
            _month,
        ),
        Action(
            "opportunities.suggest",
            "Ask the opportunity analyst for content ideas from your research findings.",
            SuggestionArgs,
            {"focus": "optional: what the ideas should be about (3 to 500 characters)"},
            "planning.write",
            lambda a: (
                "Ask the opportunity analyst for ideas"
                + (f" about {_quoted(a.focus)}." if a.focus else " from your research.")
            ),
        ),
        Action(
            "website.seo_suggest",
            "Ask the SEO strategist for better page titles and descriptions for Google, for "
            "one of your sites.",
            SeoArgs,
            {"site_id": "the id of the site"},
            "creative.write",
            lambda a: "Ask the SEO strategist for better titles and descriptions for this site.",
        ),
        Action(
            "autonomy.change",
            "Change how much the AI may do on its own.",
            AutonomyArgs,
            {
                "level": "optional: the level, 1 (only suggests) to 5 (acts alone)",
                "department": "optional: the kind of work (a department key)",
                "action_type": "optional: the action (an action type key)",
            },
            "autonomy.manage",
            lambda a: "Open Autonomy to change the level.",
            step_up=True,
            page="autonomy",
        ),
        Action(
            "budget.change",
            "Make, raise, lower or end a budget.",
            BudgetArgs,
            {"budget_id": "optional: the id of the budget"},
            "budget.manage",
            lambda a: "Open Budgets to change it.",
            step_up=True,
            page="budgets",
        ),
        Action(
            "pause.change",
            "Pause the AI's outside actions, or start them again.",
            PauseArgs,
            {"scope": "optional: org (everything) or brand (this brand)"},
            "governance.manage",
            lambda a: "Open Pause switches.",
            step_up=True,
            page="pauses",
        ),
        Action(
            "policy.change",
            "Change the policy rules every AI action is checked against.",
            NoArgs,
            {},
            "governance.manage",
            lambda a: "Open Policy rules to change them.",
            step_up=True,
            page="policies",
        ),
    )
}

MAX_ARGS: Final = 6


def parsed(action: Action, stored: dict[str, Any]) -> BaseModel:
    """A stored proposal's arguments, as the model its action takes (checked when it was
    proposed; checked again here, since what runs must fit)."""
    return action.args.model_validate(stored)


def offered(permissions: frozenset[str]) -> list[Action]:
    """The actions a person may confirm in the chat (step-up ones are links, not offers)."""
    return [a for a in ACTIONS.values() if not a.step_up and a.permission in permissions]


@dataclass(frozen=True)
class Checked:
    """A proposal that passed, a page to open instead (step-up), or why it was dropped."""

    proposal: dict[str, Any] | None = None
    link: tuple[str, str | None, dict[str, Any]] | None = None
    dropped: dict[str, str] | None = None


def _drop(key: str, reason: str) -> Checked:
    return Checked(dropped={"kind": "proposal", "key": key[:80], "reason": reason})


def check(key: str, pairs: list[tuple[str, str]], permissions: frozenset[str]) -> Checked:
    """One proposal: ``pairs`` are its arguments as the model gave them (names and text)."""
    action = ACTIONS.get(key)
    if action is None:
        return _drop(key, "unknown_action")
    names = [n for n, _ in pairs]
    if len(names) != len(set(names)) or len(names) > MAX_ARGS:
        return _drop(key, "invalid_arguments")
    raw: dict[str, Any] = {n: v for n, v in pairs if v is not None and str(v).strip() != ""}
    try:
        args = action.args.model_validate(raw)
    except ValidationError:
        return _drop(key, "invalid_arguments")
    body = args.model_dump(mode="json", exclude_none=True)
    if action.step_up:
        assert action.page is not None  # noqa: S101 (checked in __post_init__)
        record = body.pop("budget_id", None)
        return Checked(link=(action.page, record, {"action": key, **body}))
    if action.permission not in permissions:
        return _drop(key, "permission_missing")
    return Checked(
        proposal={
            "action": key,
            "args": body,
            "permission": action.permission,
            "summary": action.summary(args),
            "status": "proposed",
        }
    )
