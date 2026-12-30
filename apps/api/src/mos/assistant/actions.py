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

Scheduled tasks (``mos.scheduled_tasks``): setting one up is one action per kind, with the
kind's permission (a results report needs ``analytics.read``, a trend check and a research
question ``knowledge.write``). Pausing, resuming and removing one name a task the assistant
read; their permission is that task's kind's, so the checks read the brand's tasks
(``Known``) and drop a task that is not the brand's, removed, or in the wrong state. The
schedule in the summary is the one that will be set up: the time zone, when not given, is
the brand's, written into the arguments.
"""

import datetime as dt
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS
from mos.iam.permissions import PERMISSIONS
from mos.measurement.registry import registry as kpi_registry
from mos.scheduled_tasks import api as schedules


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
    """Only keys from the governance catalogue: the page and the chat show their labels, so
    model text never stands in for a setting."""

    level: int | None = Field(default=None, ge=1, le=5)
    department: str | None = Field(default=None, max_length=40)
    action_type: str | None = Field(default=None, max_length=60)

    @field_validator("department")
    @classmethod
    def _department(cls, value: str | None) -> str | None:
        if value is not None and value not in DEPARTMENTS:
            raise ValueError("a department key of the governance catalogue")
        return value

    @field_validator("action_type")
    @classmethod
    def _action_type(cls, value: str | None) -> str | None:
        if value is not None and value not in ACTION_TYPES:
            raise ValueError("an action type key of the governance catalogue")
        return value


# The levels' names, as the AI permissions page shows them (apps/web lib/autonomy.ts LEVELS).
LEVEL_NAMES: Final[dict[int, str]] = {
    1: "Suggest only",
    2: "Prepare for you",
    3: "Ask first",
    4: "Routine work alone",
    5: "Act within limits",
}


class AutonomySetArgs(AutonomyArgs):
    """One AI permission level for this brand: for one action, or for one kind of work (the
    catalogue keys ``AutonomyArgs`` checks)."""

    level: int = Field(ge=1, le=5)

    @model_validator(mode="after")
    def _one_scope(self) -> "AutonomySetArgs":
        if (self.department is None) == (self.action_type is None):
            raise ValueError("name one action type or one department, not both")
        return self


class PauseSetArgs(_Args):
    """Pause the AI's outside actions for this brand or the whole organization, or start
    them again (``paused`` false)."""

    scope: Literal["org", "brand"]
    paused: bool


# --- work passed to the AI team -----------------------------------------------------------

VIDEO_FORMATS: Final = ("shorts", "reel", "tiktok", "post", "linkedin", "square")
VIDEO_WORDS: Final[dict[str, str]] = {
    "shorts": "YouTube Shorts",
    "reel": "Instagram Reel",
    "tiktok": "TikTok",
    "post": "feed post",
    "linkedin": "LinkedIn",
    "square": "square",
}


class MakePostArgs(_Args):
    # A calendar entry calendar.read showed, with no brief started yet.
    calendar_entry_id: UUID
    say: str | None = Field(default=None, min_length=3, max_length=300)


class PlanMonthArgs(_Args):
    # An active goal goals.read showed.
    objective_id: UUID
    month: date = Field(description="Any day of the month to plan; this month or later.")
    posts: int = Field(default=12, ge=1, le=60)


class MonthPostsArgs(_Args):
    month: date = Field(description="Any day of the month; this month or later.")


def month_words(month: date) -> str:
    return month.strftime("%B %Y")


class MakeVideoArgs(_Args):
    idea: str = Field(min_length=3, max_length=200)
    seconds: int = Field(default=30, ge=6, le=60)
    format: Literal["shorts", "reel", "tiktok", "post", "linkedin", "square"] = "reel"

    @field_validator("idea")
    @classmethod
    def _spaces(cls, value: str) -> str:
        return " ".join(value.split())


def _make_post(named: "Named") -> str:
    # ``Known.entries`` names it: "“topic” (Friday 2 January, instagram)".
    return (
        f"Your AI team makes the post for {named.name}: a brief for you to approve, then the "
        "writer drafts it and the checkers review it. Every step waits for your team's yes."
    )


def _plan_month(named: "Named") -> str:
    assert isinstance(named.args, PlanMonthArgs)  # noqa: S101 (its args)
    return (
        f"Your AI team plans {month_words(named.args.month)} around your goal "
        f"\u201c{named.name}\u201d: ideas, a strategy and about {named.args.posts} posts on the "
        "calendar, all for you to approve in one go. It uses credits as Plan my month does."
    )


def _month_posts(args: MonthPostsArgs) -> str:
    return (
        f"Your AI team makes every post planned for {month_words(args.month)} that has no "
        "brief yet: each brief waits for your yes, then the writer drafts the post and the "
        "checkers review it, and you pick its pictures. Each post waits for your team's yes."
    )


def _make_video(args: MakeVideoArgs) -> str:
    return (
        f"The AI video director plans a {args.seconds}-second {VIDEO_WORDS[args.format]} video "
        f"about \u201c{args.idea}\u201d: the hook, the scenes and the ending, for you to adjust "
        "before it is made."
    )


# What happens once the team's work is approved, by the brand's AI permission level for the
# step that goes out (``Action.follows``): the level's own name, as the AI permissions page.
_THEN: Final[dict[int, str]] = {
    1: "nothing goes out by itself",
    2: "you start it yourself",
    3: "someone on your team approves it first",
    4: "routine ones go out by themselves, anything unusual waits for approval",
    5: "it goes out by itself, within your rules and budgets",
}
FOLLOWS_WORDS: Final[dict[str, str]] = {"content.publish": "Publish content"}


def then_text(action_type: str, level: int) -> str:
    """The card's last sentence: what the AI may do after the team's work, at this level."""
    return (
        f"Publishing then follows your AI permission for \u201c{FOLLOWS_WORDS[action_type]}"
        f"\u201d, \u201c{LEVEL_NAMES[level]}\u201d: {_THEN[level]}."
    )


def _level(args: AutonomySetArgs) -> str:
    what = f"the action {args.action_type}" if args.action_type else f"the {args.department} work"
    return (
        f"Set the AI permission for {what} in this brand to level {args.level}, "
        f"\u201c{LEVEL_NAMES[args.level]}\u201d."
    )


def _pause(args: PauseSetArgs) -> str:
    where = "the whole organization" if args.scope == "org" else "this brand"
    if args.paused:
        return f"Pause every outside action of the AI for {where}, until someone starts it again."
    return f"Start the AI's outside actions again for {where}."


class BudgetArgs(_Args):
    budget_id: UUID | None = None


class PauseArgs(_Args):
    scope: Literal["org", "brand"] | None = None


# --- scheduled tasks ------------------------------------------------------------------------

WEEKDAYS: Final = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DEFAULT_TIME: Final = "09:00"
_CLOCK = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)$")


class ScheduleArgs(_Args):
    """When a scheduled task runs. Weekly without a day is Monday, monthly the 1st."""

    cadence: Literal["daily", "weekly", "monthly"]
    time: str = DEFAULT_TIME
    day: str | None = Field(default=None, max_length=12)
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("time")
    @classmethod
    def _clock(cls, value: str) -> str:
        found = _CLOCK.match(value)
        if found is None:
            raise ValueError("a time of day is HH:MM on a 24-hour clock")
        return f"{int(found[1]):02d}:{found[2]}"

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("an IANA time zone, such as Asia/Kolkata") from None
        return value

    @model_validator(mode="after")
    def _day(self) -> "ScheduleArgs":
        if self.cadence == "daily":
            if self.day is not None:
                raise ValueError("a daily task names no day")
        elif self.cadence == "weekly":
            given = (self.day or WEEKDAYS[0]).casefold()
            named = [w for w in WEEKDAYS if given in (w.casefold(), w[:3].casefold())]
            if not named:
                raise ValueError("a weekly task names a weekday, Monday to Sunday")
            self.day = named[0]
        else:
            if not (self.day or "1").isdigit() or not 1 <= int(self.day or "1") <= 28:
                raise ValueError("a monthly task names a day of the month, 1 to 28")
            self.day = str(int(self.day or "1"))
        return self

    @property
    def weekday(self) -> int | None:
        return WEEKDAYS.index(self.day) + 1 if self.cadence == "weekly" and self.day else None

    @property
    def day_of_month(self) -> int | None:
        return int(self.day) if self.cadence == "monthly" and self.day else None

    @property
    def time_of_day(self) -> dt.time:
        return dt.time.fromisoformat(self.time)

    def params(self) -> dict[str, Any]:
        """The kind's parameters (``mos.scheduled_tasks``)."""
        return {}

    def schedule(self, timezone: str) -> schedules.Schedule:
        return schedules.Schedule(
            cadence=self.cadence,
            time_of_day=self.time_of_day,
            timezone=self.timezone or timezone,
            weekday=self.weekday,
            day_of_month=self.day_of_month,
        )


def _kind_params(kind: str, params: dict[str, Any]) -> None:
    """The kind's own parameter model (``mos.scheduled_tasks``) accepts them."""
    try:
        schedules.kind_of(kind).params.model_validate(params)
    except ValidationError as exc:
        raise ValueError(f"not parameters of a {kind}: {exc.error_count()} errors") from None


class ResultsReportScheduleArgs(ScheduleArgs):
    # KPI keys, separated by commas; none: the KPIs the brand's goals target when it runs.
    kpis: str | None = Field(default=None, max_length=400)

    @property
    def kpi_keys(self) -> list[str]:
        return [k.strip() for k in (self.kpis or "").split(",") if k.strip()]

    @model_validator(mode="after")
    def _known_kpis(self) -> "ResultsReportScheduleArgs":
        _kind_params("results_report", self.params())
        self.kpis = ", ".join(self.kpi_keys) or None
        return self

    def params(self) -> dict[str, Any]:
        return {"kpis": self.kpi_keys}


class TrendCheckScheduleArgs(ScheduleArgs):
    data_source_id: UUID | None = None

    def params(self) -> dict[str, Any]:
        return {"data_source_id": str(self.data_source_id) if self.data_source_id else None}


class WeeklyReviewScheduleArgs(ScheduleArgs):
    def params(self) -> dict[str, Any]:
        return {}


class AiSearchCheckScheduleArgs(ScheduleArgs):
    def params(self) -> dict[str, Any]:
        return {}


class ResearchQuestionScheduleArgs(ScheduleArgs):
    question: str = Field(min_length=3, max_length=500)

    @field_validator("question")
    @classmethod
    def _spaces(cls, value: str) -> str:
        return " ".join(value.split())

    @model_validator(mode="after")
    def _plain(self) -> "ResearchQuestionScheduleArgs":
        _kind_params("research_question", self.params())
        return self

    def params(self) -> dict[str, Any]:
        return {"question": self.question}


class TaskArgs(_Args):
    task_id: UUID


class PauseTaskArgs(TaskArgs):
    # Taken (the catalogue the evaluated assistant knows offers it) but never kept: the card
    # does not show it, and a reason stored in the person's name is the code's sentence
    # (``executors.PAUSED_FROM_CHAT``), not model text.
    reason: str | None = Field(default=None, min_length=1, max_length=300, exclude=True)


@dataclass(frozen=True)
class TaskView:
    """One of the brand's scheduled tasks (not removed), as the checks need it."""

    kind: str
    title: str
    status: str
    # When it runs, in words (``schedules.schedule_text``).
    when: str
    # Whether the person someone else's rule lets through: they made it, or they hold what its
    # kind asks of others (``schedules.can_manage_task``). The kind's own permission is
    # checked apart, from the permissions the check is given.
    theirs_to_manage: bool = True


@dataclass(frozen=True)
class Known:
    """What the checks read from the brand: its time zone, today there, its scheduled tasks,
    its active sites and its Search Console report sources (by id, with their names)."""

    timezone: str
    tasks: Mapping[UUID, TaskView] = field(default_factory=dict)
    # Today in the brand's time zone; None: not read (no date argument is checked).
    today: date | None = None
    sites: Mapping[UUID, str] = field(default_factory=dict)
    sources: Mapping[UUID, str] = field(default_factory=dict)
    # Calendar entries the AI team may still make (no brief started), by id, with how the
    # card names them; and the brand's AI permission level for each step a request's work
    # leads to (``Action.follows``), as governance resolves it for the brand.
    entries: Mapping[UUID, str] = field(default_factory=dict)
    levels: Mapping[str, int] = field(default_factory=dict)
    # The brand's active goals, by id, with their names.
    goals: Mapping[UUID, str] = field(default_factory=dict)


@dataclass(frozen=True)
class OnTask:
    """What the summary of an action on a task renders from."""

    args: TaskArgs
    task: TaskView


@dataclass(frozen=True)
class Named:
    """What the summary of an action on a named record renders from."""

    args: Any
    name: str


@dataclass(frozen=True)
class Action:
    key: str
    # In plain words, for the person and for the model.
    description: str
    args: type[_Args]
    # What each argument takes, in plain words (the model fills them in as text).
    takes: dict[str, str]
    # The permission a person needs to do the same in the app. None: the scheduled task the
    # action names decides (its kind's permission).
    permission: str | None
    # Renders the summary the person confirms, from the checked arguments (an ``OnTask`` for
    # an action on a scheduled task).
    summary: Callable[[Any], str]
    # Needs the second sign-in on its page: offered as a link to ``page``, never run here.
    step_up: bool = False
    page: str | None = None
    # Sets up a scheduled task of this kind (``mos.scheduled_tasks``).
    schedules: str | None = None
    # Pauses, resumes or removes a scheduled task, in the task states it may have.
    on_task: frozenset[str] | None = None
    # Names one of the brand's records (``Known.sites`` or ``Known.sources``, by the args'
    # one id): its summary renders from a ``Named``, so the card says which one.
    names: Literal["sites", "sources", "entries", "goals"] | None = None
    # The step that goes out once the work is approved (department, action type): the card
    # ends with what the brand's AI permission level for it lets the AI do then.
    follows: tuple[str, str] | None = None
    # A settings change confirmed in the chat: it runs only after a recent sign-in with the
    # second factor when it gives the AI more room (raising a level, starting it again),
    # exactly as on its page (``executors.SETTINGS``).
    settings: bool = False
    # The assistant's first version that knows this action: older versions are not offered
    # it (their evaluation did not cover it).
    since: int = 1

    def __post_init__(self) -> None:
        if self.permission is not None and self.permission not in PERMISSIONS:
            raise ValueError(f"{self.key}: unknown permission {self.permission}")
        if (self.permission is None) != (self.on_task is not None):
            raise ValueError(f"{self.key}: only an action on a task takes the task's permission")
        if self.schedules is not None and (
            self.permission != schedules.kind_of(self.schedules).permission
        ):
            raise ValueError(f"{self.key}: needs the permission of its kind")
        if self.step_up and self.page is None:
            raise ValueError(f"{self.key}: a step-up action links to its page")
        if set(self.takes) != set(self.args.model_fields):
            raise ValueError(f"{self.key}: describe every argument")


def _quoted(text: str) -> str:
    return f"\u201c{text}\u201d"


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _report(args: ResultsReportScheduleArgs) -> str:
    period = "month" if args.cadence == "monthly" else "week"
    names = [d.name for k in args.kpi_keys if (d := kpi_registry().get(k)) is not None]
    kpis = _listed(names) if names else "the KPIs your goals use"
    return f"Save a results report of the last whole {period} {_when(args)}: {kpis}."


def _when(args: ScheduleArgs) -> str:
    assert args.timezone is not None  # noqa: S101 (``check`` gives the brand's)
    return schedules.describe(args.schedule(args.timezone))


def _month(args: MonthlyPlanArgs) -> str:
    return (
        f"Ask the planner to draft a calendar plan for {args.month:%B %Y} with up to "
        f"{args.entries_wanted} posts, for you to approve."
    )


_SCHEDULE_TAKES: Final = {
    "cadence": "daily, weekly or monthly",
    "time": "the time of day on a 24-hour clock, as HH:MM (09:00 if not said)",
    "day": (
        "weekly: the weekday, such as Monday (Monday if not said); monthly: the day of the "
        "month, 1 to 28 (1 if not said); daily: leave it out"
    ),
    "timezone": "optional: an IANA time zone such as Asia/Kolkata (else the brand's own)",
}
_TASK_ID: Final = "the task_id of one of the brand's scheduled tasks, as schedules.read shows it"
_ACTIVE: Final = frozenset({"active"})
_PAUSED: Final = frozenset({"paused"})


def _task(a: OnTask) -> str:
    return f"\u201c{a.task.title}\u201d ({a.task.when})"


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
            lambda a: (
                f"Ask the keyword analyst about the search report {_quoted(a.name)}: "
                f"{_quoted(a.args.question)}"
            ),
            names="sources",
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
            lambda a: (
                f"Ask the SEO strategist for better titles and descriptions for {_quoted(a.name)}."
            ),
            names="sites",
        ),
        Action(
            "schedule.results_report",
            "Set up a results report that is saved on a schedule: the brand's KPIs for the "
            "last whole week (or month, when monthly), as measurement computes them.",
            ResultsReportScheduleArgs,
            {
                "kpis": "optional: KPI keys from kpis.read, separated by commas (else the KPIs "
                "the brand's goals use)",
                **_SCHEDULE_TAKES,
            },
            schedules.kind_of("results_report").permission,
            _report,
            schedules="results_report",
        ),
        Action(
            "schedule.trend_check",
            "Set up a trend check on a schedule: it looks for rising and new searches in the "
            "brand's Search Console numbers each time.",
            TrendCheckScheduleArgs,
            {
                "data_source_id": "optional: the id of one Search Console data source, when "
                "the brand has several",
                **_SCHEDULE_TAKES,
            },
            schedules.kind_of("trend_check").permission,
            lambda a: f"Look for rising searches {_when(a)}.",
            schedules="trend_check",
        ),
        Action(
            "schedule.ai_search_check",
            "Set up an AI search check on a schedule: it asks ChatGPT, Gemini, Perplexity, "
            "Claude and DeepSeek the questions your customers ask and reads whether they name "
            "the business.",
            AiSearchCheckScheduleArgs,
            dict(_SCHEDULE_TAKES),
            schedules.kind_of("ai_search_check").permission,
            lambda a: f"Check whether AI assistants name the business {_when(a)}.",
            schedules="ai_search_check",
        ),
        Action(
            "schedule.weekly_review",
            "Set up the weekly marketing review on a schedule: last week against the week "
            "before, and the top three things to do next.",
            WeeklyReviewScheduleArgs,
            dict(_SCHEDULE_TAKES),
            schedules.kind_of("weekly_review").permission,
            lambda a: f"Make the weekly marketing review {_when(a)}.",
            schedules="weekly_review",
        ),
        Action(
            "schedule.research_question",
            "Ask the research agent the same question on a schedule; each answer waits for "
            "you to accept its findings.",
            ResearchQuestionScheduleArgs,
            {
                "question": "the question, in the person's words (3 to 500 characters)",
                **_SCHEDULE_TAKES,
            },
            schedules.kind_of("research_question").permission,
            lambda a: f"Ask the research agent {_when(a)}: {_quoted(a.params()['question'])}",
            schedules="research_question",
        ),
        Action(
            "schedule.pause",
            "Pause one of the brand's scheduled tasks until it is resumed.",
            PauseTaskArgs,
            {
                "task_id": _TASK_ID,
                "reason": "optional: why, in the person's words (up to 300 characters)",
            },
            None,
            lambda a: f"Pause {_task(a)} until you resume it.",
            on_task=_ACTIVE,
        ),
        Action(
            "schedule.resume",
            "Start a paused scheduled task again, from its next time.",
            TaskArgs,
            {"task_id": _TASK_ID},
            None,
            lambda a: f"Resume {_task(a)}.",
            on_task=_PAUSED,
        ),
        Action(
            "schedule.remove",
            "Remove one of the brand's scheduled tasks for good; its past runs and reports "
            "are kept.",
            TaskArgs,
            {"task_id": _TASK_ID},
            None,
            lambda a: f"Remove {_task(a)} for good. Its past runs and reports are kept.",
            on_task=_ACTIVE | _PAUSED,
        ),
        Action(
            "team.make_post",
            "Have the AI team make the post for one calendar entry that has no brief yet "
            "(read calendar.read for its entry_id): a brief for approval, then the writer, "
            "the checkers and the channel post.",
            MakePostArgs,
            {
                "calendar_entry_id": "the entry_id calendar.read showed (ai_team_can_make_it)",
                "say": "optional: what the post should say, in the person's words (3 to 300)",
            },
            "creative.write",
            _make_post,
            names="entries",
            follows=("organic_social", "content.publish"),
            since=3,
        ),
        Action(
            "team.plan_month",
            "Have the AI team plan a month around one active goal (read goals.read for its "
            "objective_id): ideas, a strategy and the calendar, approved in one go.",
            PlanMonthArgs,
            {
                "objective_id": "the objective_id goals.read showed",
                "month": "any day of the month to plan, as YYYY-MM-DD (this month or later)",
                "posts": "optional: about how many posts, 1 to 60 (12 if not said)",
            },
            "planning.write",
            _plan_month,
            names="goals",
            since=3,
        ),
        Action(
            "team.make_month_posts",
            "Have the AI team make every post planned for a month that has no brief yet, "
            "after its plan is approved (each as team.make_post does).",
            MonthPostsArgs,
            {"month": "any day of the month, as YYYY-MM-DD (this month or later)"},
            "creative.write",
            _month_posts,
            follows=("organic_social", "content.publish"),
            since=3,
        ),
        Action(
            "team.make_video",
            "Have the AI video director plan a short video from an idea: the hook, the "
            "scenes and the ending, for the person to adjust before it is made.",
            MakeVideoArgs,
            {
                "idea": "what the video is about, in the person's words (3 to 200 characters)",
                "seconds": "optional: how long, 6 to 60 (30 if not said)",
                "format": "optional: shorts, reel, tiktok, post, linkedin or square (reel)",
            },
            "creative.write",
            _make_video,
            follows=("organic_social", "content.publish"),
            since=3,
        ),
        Action(
            "team.ad_review",
            "Have the paid media agent look at the brand's running ad campaigns and suggest "
            "changes (budgets, pausing, audiences), each waiting for a person's yes.",
            NoArgs,
            {},
            "ads.manage",
            lambda a: (
                "The paid media agent looks at your running campaigns and suggests changes. "
                "Each change waits for your yes on Ads; nothing is spent or changed before."
            ),
            since=3,
        ),
        Action(
            "team.reply_suggestions",
            "Have the community manager sort the new comments nobody has looked at and "
            "suggest replies, each waiting for a person.",
            NoArgs,
            {},
            "actions.execute",
            lambda a: (
                "The community manager sorts your new comments and suggests a reply to each. "
                "The replies wait for you in Comments and messages."
            ),
            since=3,
        ),
        Action(
            "team.trend_scout",
            "Have the trend scout look for the big events and viral trends coming up for the "
            "brand's countries and industry.",
            NoArgs,
            {},
            "creative.write",
            lambda a: (
                "The trend scout looks for big events and viral trends coming up. They will "
                "show in the Studio under What's coming up."
            ),
            since=3,
        ),
        Action(
            "autonomy.set",
            "Set the AI permission level for one action or one kind of work in this brand. "
            "Read settings.read first; the person confirms it, with their sign-in code when "
            "it gives the AI more room.",
            AutonomySetArgs,
            {
                "level": "the level, 1 (only suggests) to 5 (acts within limits)",
                "department": "the kind of work (a department key), or",
                "action_type": "the action (an action type key)",
            },
            "autonomy.manage",
            _level,
            settings=True,
            since=3,
        ),
        Action(
            "pause.set",
            "Pause the AI's outside actions for this brand or the whole organization, or "
            "start them again. Starting again asks for the sign-in code.",
            PauseSetArgs,
            {"scope": "org (everything) or brand (this brand)", "paused": "true or false"},
            "governance.manage",
            _pause,
            settings=True,
            since=3,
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


def may_offer(action: Action, permissions: frozenset[str]) -> bool:
    """An action on a task: the person may manage a task of some kind."""
    if action.permission is not None:
        return action.permission in permissions
    return any(k.permission in permissions for k in schedules.catalogue())


def offered(permissions: frozenset[str], version: int | None = None) -> list[Action]:
    """The actions a person may confirm in the chat (step-up ones are links, not offers),
    known to the assistant's ``version`` (None: every one)."""
    return [
        a
        for a in ACTIONS.values()
        if not a.step_up and may_offer(a, permissions) and (version is None or a.since <= version)
    ]


@dataclass(frozen=True)
class Checked:
    """A proposal that passed, a page to open instead (step-up), or why it was dropped."""

    proposal: dict[str, Any] | None = None
    link: tuple[str, str | None, dict[str, Any]] | None = None
    dropped: dict[str, str] | None = None


# Why ``check`` drops a proposal (the web app has a sentence for each, and a test checks it).
DROP_REASONS: Final = frozenset(
    {
        "unknown_action",
        "invalid_arguments",
        "permission_missing",
        "month_passed",
        "unknown_task",
        "unknown_site",
        "unknown_source",
        "unknown_entry",
        "unknown_goal",
        *(f"task_{s}" for s in ("active", "paused", "removed")),
    }
)


def _drop(key: str, reason: str) -> Checked:
    return Checked(dropped={"kind": "proposal", "key": key[:80], "reason": reason})


def _first_of(day: date) -> date:
    return day.replace(day=1)


def check(
    key: str,
    pairs: list[tuple[str, str]],
    permissions: frozenset[str],
    known: Known | None = None,
) -> Checked:
    """One proposal: ``pairs`` are its arguments as the model gave them (names and text).
    ``known``: what the checks read from the brand (needed for scheduled tasks and for the
    sites and reports an action names; its ``today`` refuses a month that has passed).

    The person's permission is checked before anything is offered, a step-up setting's
    link too: a link to a change their rights do not allow is no offer to make."""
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
    if action.on_task is not None:
        return _on_task(action, args, permissions, known)
    if action.permission is None or action.permission not in permissions:
        return _drop(key, "permission_missing")
    if action.step_up:
        assert action.page is not None  # noqa: S101 (checked in __post_init__)
        record = body.pop("budget_id", None)
        return Checked(link=(action.page, record, {"action": key, **body}))
    today = known.today if known is not None else None
    month = (
        getattr(args, "month", None)
        if isinstance(args, MonthlyPlanArgs | PlanMonthArgs | MonthPostsArgs)
        else None
    )
    if isinstance(month, date) and today is not None and month < _first_of(today):
        return _drop(key, "month_passed")
    if action.names is not None:
        return _named(action, args, body, known)
    if action.schedules is not None:
        if known is None:
            return _drop(key, "invalid_arguments")
        body["timezone"] = body.get("timezone") or known.timezone
        args = action.args.model_validate(body)
    return _proposal(action, body, action.permission, _then(action, action.summary(args), known))


def _then(action: Action, summary: str, known: Known | None) -> str:
    """The summary, and what the AI may do once the work is approved, from the brand's level
    for the step it leads to (read with the reply; without it the card says nothing more)."""
    if action.follows is None or known is None:
        return summary
    level = known.levels.get(action.follows[1])
    return summary if level is None else f"{summary} {then_text(action.follows[1], level)}"


def _named(action: Action, args: BaseModel, body: dict[str, Any], known: Known | None) -> Checked:
    """The site or report the action names must be the brand's (an active site; a source
    that cites a Search Console report), and the card names it."""
    assert action.permission is not None  # noqa: S101 (checked in check)
    if isinstance(args, SeoArgs):
        found, reason = (known.sites if known else {}).get(args.site_id), "unknown_site"
    elif isinstance(args, MakePostArgs):
        found = (known.entries if known else {}).get(args.calendar_entry_id)
        reason = "unknown_entry"
    elif isinstance(args, PlanMonthArgs):
        found = (known.goals if known else {}).get(args.objective_id)
        reason = "unknown_goal"
    else:
        assert isinstance(args, KeywordQuestionArgs)  # noqa: S101 (the actions that name one)
        found, reason = (known.sources if known else {}).get(args.source_id), "unknown_source"
    if found is None:
        return _drop(action.key, reason)
    return _proposal(
        action, body, action.permission, _then(action, action.summary(Named(args, found)), known)
    )


def _proposal(action: Action, body: dict[str, Any], permission: str, summary: str) -> Checked:
    return Checked(
        proposal={
            "action": action.key,
            "args": body,
            "permission": permission,
            "summary": summary,
            "status": "proposed",
        }
    )


def _on_task(
    action: Action, args: BaseModel, permissions: frozenset[str], known: Known | None
) -> Checked:
    """The task must be the brand's and not removed, the person may manage its kind, and it
    is in a state the action changes (pausing an active one, resuming a paused one)."""
    assert isinstance(args, TaskArgs)  # noqa: S101 (an action on a task takes its id)
    assert action.on_task is not None  # noqa: S101
    task = known.tasks.get(args.task_id) if known is not None else None
    if task is None:
        return _drop(action.key, "unknown_task")
    permission = schedules.kind_of(task.kind).permission
    if permission not in permissions or not task.theirs_to_manage:
        return _drop(action.key, "permission_missing")
    if task.status not in action.on_task:
        return _drop(action.key, f"task_{task.status}")
    body = args.model_dump(mode="json", exclude_none=True)
    return _proposal(action, body, permission, action.summary(OnTask(args, task)))
