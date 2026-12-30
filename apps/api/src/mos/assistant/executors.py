"""What a confirmed request runs (``mos.assistant.actions``).

Each executor calls one public function of the module that owns the work, with the
OrgContext of the person who confirmed it, as the app's own route for it does: the person is
the one who asked (``requested_by``), and the module's own checks and audit events apply.
None has an outside side effect: each records a request that a workflow answers later (an
agent run whose result waits for people), or reads the brand's own stored numbers (looking
for rising searches). A module's refusal (a ``ProblemError``) is the request's failure, in
its words.

Scheduled tasks are set up, paused, resumed and removed through ``mos.scheduled_tasks.api``
as the person (each runs as the person who set it up, with their permissions at run time;
a removed task is kept, never deleted). ``missing_permission`` is the check before any of it
runs: the action's permission, or, for a scheduled task, its kind's (``can_manage``, which
also needs the brand), read again from the task the action names.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import proposals as ad_reviews
from mos.assistant.actions import (
    LEVEL_NAMES,
    Action,
    AutonomySetArgs,
    KeywordQuestionArgs,
    MakePostArgs,
    MakeVideoArgs,
    MonthlyPlanArgs,
    MonthPostsArgs,
    PauseSetArgs,
    PauseTaskArgs,
    PlanMonthArgs,
    ResearchQuestionArgs,
    ScheduleArgs,
    SeoArgs,
    SuggestionArgs,
    TaskArgs,
)
from mos.community import triage
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.creative import auto_posts, video_director
from mos.governance import autonomy
from mos.governance import service as governance
from mos.opportunities import suggestions
from mos.planning import calendar, month_kits, monthly
from mos.research import questions, trend_scouts, trends
from mos.research import service as research
from mos.scheduled_tasks import api as schedules
from mos.website import seo, sites

# The page that lists the brand's scheduled tasks (a destination of the assistant).
SCHEDULES_PAGE: Final = "schedules"

# The reason a task paused from the chat keeps: the code's sentence, never model text (the
# card the person confirmed did not show any other).
PAUSED_FROM_CHAT: Final = "Paused from the chat."


@dataclass(frozen=True)
class Done:
    """What the request made, the page that shows it (None: no page of the app shows it yet;
    the person asks the assistant), and a sentence for the person."""

    kind: str
    id: UUID | None
    path: str | None
    sentence: str


Executor = Callable[[AsyncSession, OrgContext, UUID, Any, date], Awaitable[Done]]


async def _research(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: ResearchQuestionArgs, today: date
) -> Done:
    row = await questions.ask(session, ctx, brand_id, question=args.question)
    return Done(
        "research_question",
        row.id,
        f"research/questions/{row.id}",
        "The research agent has your question. Its answer will be on Research questions, "
        "with findings for you to accept or reject.",
    )


async def _keywords(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: KeywordQuestionArgs, today: date
) -> Done:
    row = await questions.ask(
        session,
        ctx,
        brand_id,
        question=args.question,
        source_ids=[args.source_id],
        agent=questions.KEYWORDS,
    )
    return Done(
        "research_question",
        row.id,
        f"research/questions/{row.id}",
        "The keyword analyst has your question. Its topics will be on Research questions, "
        "for you to accept or reject.",
    )


async def _trends(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: Any, today: date
) -> Done:
    found = await trends.detect(
        session, ctx, brand_id, today=today, realm=await research.org_realm(session, ctx)
    )
    count = len(found.created)
    words = (
        "No new rising searches"
        if count == 0
        else f"{count} new rising search{'' if count == 1 else 'es'}"
    )
    return Done(
        "trend_detection",
        found.comparison.data_source_id,
        "opportunities",
        f"{words} in the last two weeks of your Search Console numbers.",
    )


async def _plan(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: MonthlyPlanArgs, today: date
) -> Done:
    row = await monthly.request_plan(
        session, ctx, brand_id, month=args.month, entries_wanted=args.entries_wanted
    )
    return Done(
        "monthly_plan",
        row.id,
        f"calendar/plans/{row.id}",
        f"The planner is drafting {row.month:%B %Y}. The plan will wait for your approval on "
        "Monthly plans.",
    )


async def _suggest(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: SuggestionArgs, today: date
) -> Done:
    row = await suggestions.ask(session, ctx, brand_id, focus=args.focus)
    return Done(
        "opportunity_suggestion",
        row.id,
        f"opportunities/suggestions/{row.id}",
        "The opportunity analyst is looking at your research findings. Its ideas will wait "
        "for you on Opportunity ideas.",
    )


async def _seo(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: SeoArgs, today: date
) -> Done:
    site = await sites.get(session, brand_id, args.site_id)
    row = await seo.ask(session, ctx, site, page_refs=None, today=today)
    return Done(
        "seo_suggestion",
        row.id,
        f"website/{site.id}/seo/{row.id}",
        "The SEO strategist is reading what we know about the site's pages. Its titles and "
        "descriptions will wait for you on the site's search suggestions.",
    )


# --- work passed to the AI team -----------------------------------------------------------


async def _make_post(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: MakePostArgs, today: date
) -> Done:
    row = await auto_posts.start(
        session,
        ctx,
        brand_id,
        auto_posts.StartIn(calendar_entry_id=args.calendar_entry_id, say=args.say),
    )
    return Done(
        "auto_post",
        row.id,
        "studio",
        "Your AI team has it. Its brief waits for your team's approval in the Studio, under "
        "Made by your AI team; each next step starts once the one before is approved.",
    )


async def _plan_month(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: PlanMonthArgs, today: date
) -> Done:
    kit = await month_kits.request(
        session,
        ctx,
        brand_id,
        month=args.month,
        objective_id=args.objective_id,
        entries_wanted=args.posts,
    )
    return Done(
        "month_kit",
        kit.id,
        f"calendar/month-plan/{kit.id}",
        "Your AI team is planning the month. The ideas, the strategy and the calendar wait "
        "for your one approval on Plan my month; approving it starts the month's posts.",
    )


# At most this many posts start from one ask (a month of daily posts).
MAX_MONTH_POSTS: Final = 31


async def _month_posts(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: MonthPostsArgs, today: date
) -> Done:
    """A post written ahead (``mos.creative.ahead``: the AI picks its pictures) for each entry
    of the month that has no brief yet; an entry that cannot start (another person started it
    meanwhile) is left out."""
    start = monthly.first_of(args.month)
    found = await calendar.entries(
        session,
        brand_id,
        start=max(start, today),
        end=monthly.last_of(start),
        statuses=("idea", "planned"),
        limit=MAX_MONTH_POSTS,
    )
    started = 0
    for entry in found:
        try:
            async with session.begin_nested():
                start_in = auto_posts.StartIn(calendar_entry_id=entry.id, ahead=True)
                await auto_posts.start(session, ctx, brand_id, start_in)
        except ProblemError:
            continue
        started += 1
    if not started:
        raise ProblemError(
            409, "nothing_planned", "nothing on the calendar that month is waiting for a post"
        )
    month = args.month.strftime("%B %Y")
    posts = "one post" if started == 1 else f"{started} posts"
    return Done(
        "auto_post",
        None,
        f"calendar/month-review/{start:%Y-%m}",
        f"Your AI team started {posts} for {month}, each written ahead with pictures the AI "
        "picks. You see them on the month's review page and approve one, several or the "
        "whole month.",
    )


async def _make_video(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: MakeVideoArgs, today: date
) -> Done:
    title = args.idea if len(args.idea) <= 60 else args.idea[:59].rstrip() + "\u2026"
    row = await video_director.request(
        session, ctx, brand_id, title=title, idea=args.idea, target_seconds=args.seconds,
        formats=[args.format],
    )  # fmt: skip
    return Done(
        "video_project",
        row.id,
        f"videos/{row.id}",
        "The AI video director is planning it. The plan will be on the video's page in a "
        "minute or so, for you to adjust before anything is made.",
    )


async def _ad_review(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: Any, today: date
) -> Done:
    row = await ad_reviews.ask(session, ctx, brand_id, None)
    return Done(
        "ad_review",
        row.id,
        "ads",
        "The paid media agent is looking at your running campaigns. Its suggested changes "
        "will wait for your yes on Ads.",
    )


async def _replies(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: Any, today: date
) -> Done:
    row = await triage.ask(session, ctx, brand_id)
    return Done(
        "comment_triage",
        row.id,
        "community",
        "The community manager is sorting your new comments. Its suggested replies will "
        "wait for you in Comments and messages.",
    )


async def _scout(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: Any, today: date
) -> Done:
    row = await trend_scouts.request(
        session, ctx, brand_id, realm=await research.org_realm(session, ctx)
    )
    return Done(
        "trend_scout",
        row.id,
        "studio",
        "The trend scout is looking. What it finds will show in the Studio under What's coming up.",
    )


# --- scheduled tasks ------------------------------------------------------------------------


def _local(at: datetime, timezone: str) -> str:
    """ "Monday 21 December 2026 at 09:00", in the task's time zone."""
    local = at.astimezone(ZoneInfo(timezone))
    return f"{local:%A} {local.day} {local:%B %Y} at {local:%H:%M}"


# Where what a run makes shows up, by kind.
_AFTER: Final[dict[str, str]] = {
    "results_report": "Each report is saved; ask me here what it says.",
    "trend_check": "New rising searches will be on Opportunities.",
    "research_question": "Each answer will wait on Research questions for you to accept.",
    "weekly_review": "Each review is saved with its top three actions; ask me here about it.",
    "ai_search_check": "Each check's answers will be on AI search.",
}


def _scheduler(kind: str) -> Executor:
    async def run(
        session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: ScheduleArgs, today: date
    ) -> Done:
        task = await schedules.create(
            session,
            ctx,
            brand_id,
            kind=kind,
            params=args.params(),
            cadence_name=args.cadence,
            time_of_day=args.time_of_day,
            timezone=args.timezone,
            weekday=args.weekday,
            day_of_month=args.day_of_month,
        )
        return Done(
            "scheduled_task",
            task.id,
            SCHEDULES_PAGE,
            f"\u201c{task.title}\u201d is set up: it runs {schedules.schedule_text(task)}, first "
            f"on {_local(task.next_run_at, task.timezone)}. {_AFTER[kind]}",
        )

    return run


async def _pause(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: PauseTaskArgs, today: date
) -> Done:
    task = await schedules.pause(session, ctx, brand_id, args.task_id, reason=PAUSED_FROM_CHAT)
    return Done(
        "scheduled_task",
        task.id,
        SCHEDULES_PAGE,
        f"Paused \u201c{task.title}\u201d. It does not run until you resume it.",
    )


async def _resume(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: TaskArgs, today: date
) -> Done:
    task = await schedules.resume(session, ctx, brand_id, args.task_id)
    return Done(
        "scheduled_task",
        task.id,
        SCHEDULES_PAGE,
        f"\u201c{task.title}\u201d runs again, next on {_local(task.next_run_at, task.timezone)}.",
    )


async def _remove(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: TaskArgs, today: date
) -> Done:
    task = await schedules.remove(session, ctx, brand_id, args.task_id)
    return Done(
        "scheduled_task",
        task.id,
        SCHEDULES_PAGE,
        f"Removed \u201c{task.title}\u201d. It will not run again; its past runs and reports "
        "are kept.",
    )


# --- settings changed in the chat ---------------------------------------------------------

# Asks for a recent sign-in with the second factor (``mos.iam.step_up.require``) naming the
# change, as the setting's own route does: raises the challenge when it is not recent.
SignIn = Callable[[str], None]
SettingsExecutor = Callable[[AsyncSession, OrgContext, UUID, Any, SignIn], Awaitable[Done]]

# The reason a change made in the chat keeps, in the person's name (never model text).
FROM_CHAT: Final = "Changed from the chat."
AUTONOMY_PAGE: Final = "autonomy"
PAUSES_PAGE: Final = "pauses"


async def _autonomy(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: AutonomySetArgs, sign_in: SignIn
) -> Done:
    """As the AI permissions page: the preview shows what the change moves, a raise carries its
    digest (the card the person confirmed named the change) and asks for the sign-in code
    once it is otherwise valid; refusing rolls it back."""
    found = await governance.preview_autonomy(
        session,
        ctx,
        autonomy.Proposed(
            args.level, brand_id=brand_id, department=args.department, action_type=args.action_type
        ),
    )
    setting, found = await governance.set_autonomy(
        session,
        ctx,
        level=args.level,
        brand_id=brand_id,
        department=args.department,
        action_type=args.action_type,
        reason=FROM_CHAT,
        acknowledged=found.digest if found.raises else None,
    )
    if found.raises:
        sign_in("governance.autonomy_raise")
    moved = len(found.changes)
    what = (
        "Nothing else changed: that was already the level there."
        if moved == 0
        else f"It changes what the AI may do in {moved} place{'' if moved == 1 else 's'}."
    )
    return Done(
        "autonomy_setting",
        setting.id,
        AUTONOMY_PAGE,
        f"Saved: level {args.level}, \u201c{LEVEL_NAMES[args.level]}\u201d. {what}",
    )


async def _pause_ai(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: PauseSetArgs, sign_in: SignIn
) -> Done:
    """Pausing more is always safe (no sign-in code); starting again lifts the active pause
    of exactly that scope and asks for the code, as the Pause switches page does."""
    scoped = brand_id if args.scope == "brand" else None
    if args.paused:
        switch, created = await governance.pause(
            session, ctx, scope_type=args.scope, brand_id=scoped, scope_key=None,
            reason=PAUSED_FROM_CHAT,
        )  # fmt: skip
        where = "this brand" if args.scope == "brand" else "the whole organization"
        return Done(
            "pause",
            switch.id,
            PAUSES_PAGE,
            f"The AI's outside actions are paused for {where}."
            if created
            else f"The AI was already paused for {where}.",
        )
    active = [
        p
        for p in await governance.active_pauses(session)
        if p.scope_type == args.scope and p.brand_id == scoped and p.scope_key is None
    ]
    if not active:
        raise ProblemError(409, "not_paused", "there is no pause of that kind to lift")
    for switch in active:
        await governance.release(session, ctx, switch.id, FROM_CHAT)
    sign_in("governance.pause_release")
    return Done(
        "pause",
        active[0].id,
        PAUSES_PAGE,
        "The AI may act again, within its permission levels. Other pauses still hold.",
    )


SETTINGS: Final[dict[str, SettingsExecutor]] = {
    "autonomy.set": _autonomy,
    "pause.set": _pause_ai,
}


async def missing_permission(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, action: Action, args: Any
) -> str | None:
    """The permission the person lacks to run ``action`` now, or None."""
    if action.on_task is not None:
        assert isinstance(args, TaskArgs)  # noqa: S101 (an action on a task takes its id)
        task = await schedules.get(session, brand_id, args.task_id)
        kind = schedules.kind_of(task.kind)
        if schedules.can_manage(ctx, brand_id, kind) and not schedules.can_manage_task(
            ctx, task, kind
        ):
            return kind.others  # someone else's task: the kind's own permission is not enough
    elif action.schedules is not None:
        kind = schedules.kind_of(action.schedules)
    else:
        assert action.permission is not None  # noqa: S101 (checked in Action)
        return None if action.permission in ctx.permissions else action.permission
    return None if schedules.can_manage(ctx, brand_id, kind) else kind.permission


EXECUTORS: Final[dict[str, Executor]] = {
    "research.ask": _research,
    "research.keywords": _keywords,
    "research.detect_trends": _trends,
    "planning.monthly_plan": _plan,
    "opportunities.suggest": _suggest,
    "website.seo_suggest": _seo,
    "schedule.results_report": _scheduler("results_report"),
    "schedule.trend_check": _scheduler("trend_check"),
    "schedule.weekly_review": _scheduler("weekly_review"),
    "schedule.ai_search_check": _scheduler("ai_search_check"),
    "schedule.research_question": _scheduler("research_question"),
    "schedule.pause": _pause,
    "schedule.resume": _resume,
    "schedule.remove": _remove,
    "team.make_post": _make_post,
    "team.make_video": _make_video,
    "team.plan_month": _plan_month,
    "team.make_month_posts": _month_posts,
    "team.ad_review": _ad_review,
    "team.reply_suggestions": _replies,
    "team.trend_scout": _scout,
}
