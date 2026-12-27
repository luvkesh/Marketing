"""Scheduled tasks: making, pausing, resuming and removing them, and running them.

Every check here is code (CLAUDE.md constraint 3): who may manage a task is the permission of
its kind, and a run acts as the person who made the task with that person's permissions at
the time it runs. When that person has lost what the task needs (membership, the permission,
the brand), the run is skipped and the task paused with the reason. While the organization is
suspended or being deleted, or a pause covers the brand or the kind's department, runs are
skipped and the task stays as it is. Every write is audited.

The runner (``ScheduledTasks`` workflow, every few minutes) asks which organizations have
tasks due (``due_orgs``), claims each organization's due tasks with ``FOR UPDATE SKIP
LOCKED`` (``claim``: one run row per task and due time, unique, and the next due time from
the cadence), then runs each claimed run once (``execute``).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, forbidden, not_found
from mos.data_rights import deletion
from mos.governance import service as governance
from mos.iam import service as iam
from mos.iam.models import AppUser
from mos.plans import features
from mos.scheduled_tasks import cadence, kinds
from mos.scheduled_tasks.kinds import Kind, RunContext
from mos.scheduled_tasks.models import ResultsReport, ScheduledTask, ScheduledTaskRun
from mos.tenancy.models import Brand, Organization

# Active tasks a brand may have at once.
MAX_ACTIVE: Final = 20
MAX_LIST: Final = 200
# Due tasks one organization's claim takes at a time; the rest wait for the next look.
MAX_CLAIM: Final = 25
# Organizations one look serves; the rest wait for the next look.
MAX_ORGS: Final = 100
# A claimed run still pending after this long was left by a runner that stopped.
STRANDED: Final = timedelta(minutes=15)

CREATED: Final = "scheduled_task.created"
PAUSED: Final = "scheduled_task.paused"
RESUMED: Final = "scheduled_task.resumed"
REMOVED: Final = "scheduled_task.removed"
UPDATED: Final = "scheduled_task.updated"
RUN_FINISHED: Final = "scheduled_task.run_finished"

RUN_ERROR: Final = "The run failed unexpectedly. The task runs again at its next time."
_SCOPES: Final = {
    "global": "Work is paused on the whole platform",
    "org": "Work is paused for the whole organization",
    "brand": "Work is paused for this brand",
    "department": "Work is paused for this kind of task's department",
}


def system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def _person(ctx: OrgContext) -> UUID:
    who = ctx.user_id or ctx.actor_id
    if ctx.actor_type != "user" or who is None:
        raise ProblemError(403, "person_required", "a person makes and manages scheduled tasks")
    return who


def _brand_access(ctx: OrgContext, brand_id: UUID) -> None:
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise not_found("brand")


def can_manage(ctx: OrgContext, brand_id: UUID, kind: Kind) -> bool:
    return kind.permission in ctx.permissions and (
        ctx.brand_ids is None or brand_id in ctx.brand_ids
    )


def _manage(ctx: OrgContext, brand_id: UUID, kind: Kind) -> UUID:
    who = _person(ctx)
    _brand_access(ctx, brand_id)
    if kind.permission not in ctx.permissions:
        raise forbidden(kind.permission)
    return who


def can_manage_task(ctx: OrgContext, task: ScheduledTask, kind: Kind) -> bool:
    """Whether this person may pause, resume, run or remove this task: the kind's permission
    and the brand, and for a task someone else made, what the kind asks for that."""
    if not can_manage(ctx, task.brand_id, kind):
        return False
    return (
        kind.others is None
        or task.created_by == (ctx.user_id or ctx.actor_id)
        or kind.others in ctx.permissions
    )


# The permissions kinds need, in the words people see (the Team page's labels), for the
# sentences stored on tasks and runs and shown on Schedules and in the chat: never a key.
RIGHT_WORDS: Final[dict[str, str]] = {
    "analytics.read": "see results",
    "knowledge.write": "change the knowledge library",
    "approvals.decide": "approve or turn down requests",
}
# Who else may change a task someone set up (``Kind.others``), in words.
OTHERS_WORDS: Final[dict[str, str]] = {
    "reports.write": "a person who may make and change reports",
    "members.manage": "a person who may change the team's rights",
}


def _manage_task(ctx: OrgContext, brand_id: UUID, task: ScheduledTask, kind: Kind) -> UUID:
    who = _manage(ctx, brand_id, kind)
    if kind.others is not None and task.created_by != who and kind.others not in ctx.permissions:
        raise ProblemError(
            403,
            "not_your_task",
            f"someone else set this up: only they, or {OTHERS_WORDS[kind.others]}, can change it",
            f"requires '{kind.others}'",
        )
    return who


def schedule_of(task: ScheduledTask) -> cadence.Schedule:
    return cadence.Schedule(
        cadence=task.cadence,  # type: ignore[arg-type]  # the table's check constraint
        time_of_day=task.time_of_day,
        timezone=task.timezone,
        weekday=task.weekday,
        day_of_month=task.day_of_month,
    )


async def _lock_brand(session: AsyncSession, brand_id: UUID) -> None:
    """Serializes counting and adding active tasks for one brand."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"scheduled_task:{brand_id}"},
    )


async def _active_count(session: AsyncSession, brand_id: UUID) -> int:
    found = await session.scalar(
        select(func.count())
        .select_from(ScheduledTask)
        .where(
            ScheduledTask.brand_id == brand_id,
            ScheduledTask.status == "active",
            ScheduledTask.removed_at.is_(None),
        )
    )
    return found or 0


async def _room(session: AsyncSession, brand_id: UUID) -> None:
    await _lock_brand(session, brand_id)
    if await _active_count(session, brand_id) >= MAX_ACTIVE:
        raise ProblemError(
            409,
            "too_many_tasks",
            f"a brand has at most {MAX_ACTIVE} active scheduled tasks; pause or remove one",
        )


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    kind: str,
    params: dict[str, Any] | None,
    cadence_name: str,
    time_of_day: time,
    timezone: str | None = None,
    weekday: int | None = None,
    day_of_month: int | None = None,
    title: str | None = None,
    realm: str | None = None,
    now: datetime | None = None,
) -> ScheduledTask:
    """A new active task, run as the person in ``ctx``, who needs the kind's permission and
    access to the brand. The time zone defaults to the brand's; the data realm to the
    organization's."""
    await features.require(session, ctx.org_id, "autopilot")
    found = kinds.kind_of(kind)
    who = _manage(ctx, brand_id, found)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    if brand.status != "active":
        raise ProblemError(409, "brand_archived", "this brand is archived")
    if not kinds.available(found):
        raise ProblemError(409, "kind_not_set_up", "this is not set up in this deployment yet")
    parsed = kinds.parse_params(found, params)
    if found.check is not None:
        await found.check(session, brand_id, parsed)
    if found.one_each:
        mine = await session.scalar(
            select(ScheduledTask.id)
            .where(
                ScheduledTask.brand_id == brand_id,
                ScheduledTask.kind == found.key,
                ScheduledTask.params == parsed.model_dump(mode="json"),
                ScheduledTask.created_by == who,
                ScheduledTask.removed_at.is_(None),
            )
            .limit(1)
        )
        if mine is not None:
            raise ProblemError(
                409, "already_on", "you already have this one", {"task_id": str(mine)}
            )
    schedule = _schedule(
        cadence_name, time_of_day, timezone or brand.timezone, weekday, day_of_month
    )
    named = " ".join((title or "").split())
    if title is not None and not 1 <= len(named) <= 200:
        raise ProblemError(422, "validation_failed", "a title has 1 to 200 characters")
    await _room(session, brand_id)
    if realm is None:
        org = await session.get(Organization, ctx.org_id)
        if org is None:
            raise not_found("organization")
        realm = org.data_realm
    if realm not in ("live", "demo", "test"):
        raise ProblemError(422, "validation_failed", f"unknown data realm {realm!r}")
    moment = now or datetime.now(UTC)
    task = ScheduledTask(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        kind=found.key,
        params=parsed.model_dump(mode="json"),
        title=named or found.title(parsed, schedule.cadence),
        cadence=schedule.cadence,
        time_of_day=schedule.time_of_day,
        timezone=schedule.timezone,
        weekday=schedule.weekday,
        day_of_month=schedule.day_of_month,
        status="active",
        next_run_at=cadence.next_run(schedule, moment),
        data_realm=realm,
        created_by=who,
    )
    session.add(task)
    await session.flush()
    await audit.record(
        session,
        ctx,
        CREATED,
        "scheduled_task",
        task.id,
        {
            "brand_id": str(brand_id),
            "kind": task.kind,
            "schedule": cadence.describe(schedule),
            "next_run_at": task.next_run_at.isoformat(),
            "realm": realm,
        },
    )
    return task


def _schedule(
    cadence_name: str,
    time_of_day: time,
    zone: str,
    weekday: int | None,
    day_of_month: int | None,
) -> cadence.Schedule:
    try:
        return cadence.Schedule(
            cadence=cadence_name,  # type: ignore[arg-type]  # checked in Schedule
            time_of_day=time_of_day.replace(second=0, microsecond=0),
            timezone=zone,
            weekday=weekday,
            day_of_month=day_of_month,
        )
    except cadence.InvalidTimezoneError as exc:
        raise ProblemError(422, "invalid_timezone", str(exc)) from None
    except ValueError as exc:
        raise ProblemError(422, "invalid_schedule", str(exc)) from None


async def update(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    task_id: UUID,
    *,
    params: dict[str, Any] | None,
    cadence_name: str,
    time_of_day: time,
    timezone: str | None = None,
    weekday: int | None = None,
    day_of_month: int | None = None,
    title: str | None = None,
    now: datetime | None = None,
) -> ScheduledTask:
    """Changes a task's schedule, parameters and name; its kind, the person it runs as, its
    data realm, its runs and its reports stay. Who may change it is who may pause it
    (``can_manage_task``). ``params`` None keeps them. ``title`` None keeps a name the person
    gave and renames one the app made (from what it does now). The time zone defaults to the
    brand's. An active task's next time is worked out again from now, or, when it was due
    and not run yet, from when it was due (so an edit never drops a run that is due); a
    paused one stays paused, with its next due time from the new schedule."""
    task, found, _ = await _managed(session, ctx, brand_id, task_id)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    old_params = found.params.model_validate(task.params)
    auto_title = task.title == found.title(old_params, task.cadence)
    parsed = old_params if params is None else kinds.parse_params(found, params)
    if params is not None and found.check is not None:
        await found.check(session, brand_id, parsed)
    if found.one_each and params is not None:
        clash = await session.scalar(
            select(ScheduledTask.id)
            .where(
                ScheduledTask.brand_id == brand_id,
                ScheduledTask.kind == found.key,
                ScheduledTask.params == parsed.model_dump(mode="json"),
                ScheduledTask.created_by == task.created_by,
                ScheduledTask.removed_at.is_(None),
                ScheduledTask.id != task.id,
            )
            .limit(1)
        )
        if clash is not None:
            raise ProblemError(
                409, "already_on", "you already have this one", {"task_id": str(clash)}
            )
    schedule = _schedule(
        cadence_name, time_of_day, timezone or brand.timezone, weekday, day_of_month
    )
    named = " ".join((title or "").split())
    if title is not None and not 1 <= len(named) <= 200:
        raise ProblemError(422, "validation_failed", "a title has 1 to 200 characters")
    old_schedule = schedule_of(task)
    before = cadence.describe(old_schedule)
    changed = parsed.model_dump(mode="json") != task.params
    task.params = parsed.model_dump(mode="json")
    if named:
        task.title = named
    elif auto_title:
        task.title = found.title(parsed, schedule.cadence)
    task.cadence = schedule.cadence
    task.time_of_day = schedule.time_of_day
    task.timezone = schedule.timezone
    task.weekday = schedule.weekday
    task.day_of_month = schedule.day_of_month
    moment = now or datetime.now(UTC)
    if task.status == "active" and task.next_run_at <= moment:
        # Already due and the runner has not looked yet: that run still happens, it is not
        # dropped (with a new schedule, at its first time from when the run was due).
        if schedule != old_schedule:
            task.next_run_at = cadence.next_run(
                schedule, task.next_run_at - timedelta(microseconds=1)
            )
    else:
        task.next_run_at = cadence.next_run(schedule, moment)
    await session.flush()
    await audit.record(
        session,
        ctx,
        UPDATED,
        "scheduled_task",
        task.id,
        {
            "brand_id": str(brand_id),
            "schedule_before": before,
            "schedule": cadence.describe(schedule),
            "params_changed": changed,
            "next_run_at": task.next_run_at.isoformat(),
        },
    )
    return task


async def list_tasks(
    session: AsyncSession, brand_id: UUID, *, status: str | None = None, limit: int = 50
) -> list[ScheduledTask]:
    """The brand's tasks that were not removed, newest first."""
    query = select(ScheduledTask).where(
        ScheduledTask.brand_id == brand_id, ScheduledTask.removed_at.is_(None)
    )
    if status is not None:
        query = query.where(ScheduledTask.status == status)
    order = (ScheduledTask.created_at.desc(), ScheduledTask.id.desc())
    return list(await session.scalars(query.order_by(*order).limit(min(limit, MAX_LIST))))


async def get(session: AsyncSession, brand_id: UUID, task_id: UUID) -> ScheduledTask:
    """A task of the brand, removed ones included (their runs and reports stay)."""
    task = await session.get(ScheduledTask, task_id)
    if task is None or task.brand_id != brand_id:
        raise not_found("scheduled task")
    return task


async def runs_of(
    session: AsyncSession, task_id: UUID, *, limit: int = 20
) -> list[ScheduledTaskRun]:
    """Newest first."""
    rows = await session.scalars(
        select(ScheduledTaskRun)
        .where(ScheduledTaskRun.task_id == task_id)
        .order_by(ScheduledTaskRun.scheduled_for.desc(), ScheduledTaskRun.id.desc())
        .limit(min(limit, MAX_LIST))
    )
    return list(rows)


async def _managed(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, task_id: UUID
) -> tuple[ScheduledTask, Kind, UUID]:
    _brand_access(ctx, brand_id)
    task = await session.get(ScheduledTask, task_id, with_for_update=True)
    if task is None or task.brand_id != brand_id:
        raise not_found("scheduled task")
    found = kinds.kind_of(task.kind)
    who = _manage_task(ctx, brand_id, task, found)
    if task.removed_at is not None:
        raise ProblemError(409, "task_removed", "this scheduled task was removed")
    return task, found, who


async def pause(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    task_id: UUID,
    *,
    reason: str,
    now: datetime | None = None,
) -> ScheduledTask:
    task, _, who = await _managed(session, ctx, brand_id, task_id)
    if task.status == "paused":
        raise ProblemError(409, "task_paused", "this scheduled task is already paused")
    why = " ".join(reason.split())
    if not 1 <= len(why) <= 300:
        raise ProblemError(422, "validation_failed", "a reason has 1 to 300 characters")
    _set_paused(task, why, who, now or datetime.now(UTC))
    await session.flush()
    await audit.record(
        session, ctx, PAUSED, "scheduled_task", task.id, {"brand_id": str(brand_id), "reason": why}
    )
    return task


def _set_paused(task: ScheduledTask, reason: str, by: UUID | None, now: datetime) -> None:
    task.status = "paused"
    task.paused_reason = reason[:300]
    task.paused_by = by
    task.paused_at = now


async def resume(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    task_id: UUID,
    *,
    now: datetime | None = None,
) -> ScheduledTask:
    """Active again from its next time after now (times missed while paused do not run).
    Refused while the person it runs as cannot do it."""
    task, found, _ = await _managed(session, ctx, brand_id, task_id)
    if task.status != "paused":
        raise ProblemError(409, "task_active", "this scheduled task is not paused")
    access = await _runs_as(session, task, found)
    if isinstance(access, Refusal):
        raise ProblemError(409, access.code, access.reason)
    await _room(session, brand_id)
    moment = now or datetime.now(UTC)
    task.status = "active"
    task.paused_reason = task.paused_by = task.paused_at = None
    task.next_run_at = cadence.next_run(schedule_of(task), moment)
    await session.flush()
    await audit.record(
        session,
        ctx,
        RESUMED,
        "scheduled_task",
        task.id,
        {"brand_id": str(brand_id), "next_run_at": task.next_run_at.isoformat()},
    )
    return task


async def remove(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    task_id: UUID,
    *,
    now: datetime | None = None,
) -> ScheduledTask:
    """Removed tasks never run again and leave the list; their runs and reports stay, and the
    audit log keeps what happened. Removing one twice changes nothing."""
    _brand_access(ctx, brand_id)
    task = await session.get(ScheduledTask, task_id, with_for_update=True)
    if task is None or task.brand_id != brand_id:
        raise not_found("scheduled task")
    who = _manage_task(ctx, brand_id, task, kinds.kind_of(task.kind))
    if task.removed_at is not None:
        return task
    task.removed_at = now or datetime.now(UTC)
    task.removed_by = who
    await session.flush()
    await audit.record(
        session, ctx, REMOVED, "scheduled_task", task.id, {"brand_id": str(brand_id)}
    )
    return task


async def run_now(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    task_id: UUID,
    *,
    now: datetime | None = None,
) -> ScheduledTaskRun:
    """Runs the task once now (as the person it runs as), whether active or paused; its next
    time does not change."""
    task, _, _ = await _managed(session, ctx, brand_id, task_id)
    moment = now or datetime.now(UTC)
    run_id = await session.scalar(
        insert(ScheduledTaskRun)
        .values(
            organization_id=task.organization_id,
            brand_id=task.brand_id,
            task_id=task.id,
            trigger="manual",
            scheduled_for=moment,
            as_user_id=task.created_by,
            status="pending",
            result_data={},
        )
        .on_conflict_do_nothing(index_elements=["task_id", "scheduled_for"])
        .returning(ScheduledTaskRun.id)
    )
    if run_id is None:
        raise ProblemError(409, "run_exists", "this task already has a run at this time")
    return await execute(session, ctx, run_id, now=moment)


# --- reports -------------------------------------------------------------------------------


async def list_reports(
    session: AsyncSession,
    brand_id: UUID,
    *,
    task_id: UUID | None = None,
    realm: str | None = None,
    limit: int = 50,
) -> list[ResultsReport]:
    """Newest period first."""
    query = select(ResultsReport).where(ResultsReport.brand_id == brand_id)
    if task_id is not None:
        query = query.where(ResultsReport.task_id == task_id)
    if realm is not None:
        query = query.where(ResultsReport.data_realm == realm)
    order = (ResultsReport.period_end.desc(), ResultsReport.created_at.desc())
    return list(await session.scalars(query.order_by(*order).limit(min(limit, MAX_LIST))))


async def get_report(session: AsyncSession, brand_id: UUID, report_id: UUID) -> ResultsReport:
    report = await session.get(ResultsReport, report_id)
    if report is None or report.brand_id != brand_id:
        raise not_found("report")
    return report


# --- the runner ------------------------------------------------------------------------


@dataclass(frozen=True)
class Refusal:
    code: str
    reason: str


async def due_orgs(session: AsyncSession, limit: int = MAX_ORGS) -> list[UUID]:
    """Organizations with tasks due or runs left pending. Their ids only, from a function
    that runs as its owner (migration 0102): the app role sees no other organization's rows."""
    found = await session.scalars(
        text("SELECT mos_scheduled_task_due_orgs(:limit)"), {"limit": limit}
    )
    return list(found)


async def claim(
    session: AsyncSession, *, now: datetime | None = None, limit: int = MAX_CLAIM
) -> list[UUID]:
    """Claims the session's organization's due tasks: a run row for each task and the time
    it was due (once; a task due several times while nothing ran gets one run), and its next
    time after now. Also returns runs a stopped runner left pending. Tasks another claim
    holds are skipped, not waited for."""
    moment = now or datetime.now(UTC)
    due = list(
        await session.scalars(
            select(ScheduledTask)
            .where(
                ScheduledTask.status == "active",
                ScheduledTask.removed_at.is_(None),
                ScheduledTask.next_run_at <= moment,
            )
            .order_by(ScheduledTask.next_run_at, ScheduledTask.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    claimed: list[UUID] = []
    for task in due:
        run_id = await session.scalar(
            insert(ScheduledTaskRun)
            .values(
                organization_id=task.organization_id,
                brand_id=task.brand_id,
                task_id=task.id,
                trigger="schedule",
                scheduled_for=task.next_run_at,
                as_user_id=task.created_by,
                status="pending",
                result_data={},
            )
            .on_conflict_do_nothing(index_elements=["task_id", "scheduled_for"])
            .returning(ScheduledTaskRun.id)
        )
        if run_id is not None:
            claimed.append(run_id)
        task.next_run_at = cadence.next_run(schedule_of(task), max(moment, task.next_run_at))
    await session.flush()
    stranded = await session.scalars(
        select(ScheduledTaskRun.id)
        .where(
            ScheduledTaskRun.status == "pending",
            ScheduledTaskRun.created_at < moment - STRANDED,
        )
        .order_by(ScheduledTaskRun.created_at, ScheduledTaskRun.id)
        .limit(limit)
    )
    return [*claimed, *(i for i in stranded if i not in claimed)]


async def _held(
    session: AsyncSession, org_id: UUID, task: ScheduledTask, kind: Kind
) -> Refusal | None:
    """Why nothing in this organization or brand may run now, if anything."""
    org = await session.get(Organization, org_id)
    if org is None or org.status != "active":
        status = org.status if org is not None else "gone"
        return Refusal("organization_inactive", f"The organization is {status}, so it did not run.")
    if await deletion.current(session, system(org_id)) is not None:
        return Refusal(
            "organization_deleting", "The organization is being deleted, so it did not run."
        )
    brand = await session.get(Brand, task.brand_id)
    if brand is None or brand.status != "active":
        return Refusal("brand_archived", "The brand is archived, so it did not run.")
    scope = await governance.covering_pause(session, task.brand_id, kind.department, None, None)
    if scope is not None:
        return Refusal("paused", f"{_SCOPES.get(scope, 'Work is paused')}, so it did not run.")
    return None


async def _runs_as(session: AsyncSession, task: ScheduledTask, kind: Kind) -> OrgContext | Refusal:
    """The person the task runs as, with their permissions now, or why they cannot."""
    try:
        ctx = await iam.context_for(session, task.organization_id, task.created_by)
    except ProblemError:
        return Refusal(
            "member_removed", "The person it runs as is no longer a member of the organization."
        )
    user = await session.get(AppUser, task.created_by)
    if user is None or user.status != "active":
        return Refusal("user_disabled", "The person it runs as can no longer sign in.")
    if ctx.brand_ids is not None and task.brand_id not in ctx.brand_ids:
        return Refusal("brand_access_lost", "The person it runs as no longer has this brand.")
    if kind.permission not in ctx.permissions:
        return Refusal(
            "permission_lost",
            "The person it runs as may no longer "
            f"{RIGHT_WORDS.get(kind.permission, 'do this kind of task')}.",
        )
    return ctx


def _finish(
    run: ScheduledTaskRun,
    status: str,
    now: datetime,
    *,
    outcome: kinds.Outcome | None = None,
    refusal: Refusal | None = None,
) -> None:
    run.status = status
    run.finished_at = now
    if outcome is not None:
        run.result = outcome.result[:500]
        run.result_ref_type = outcome.ref_type
        run.result_ref_id = outcome.ref_id
        run.result_data = outcome.data
    if refusal is not None:
        run.reason_code = refusal.code
        run.reason = refusal.reason[:500]


async def execute(
    session: AsyncSession, actor: OrgContext, run_id: UUID, *, now: datetime | None = None
) -> ScheduledTaskRun:
    """Runs one pending run once, in the caller's transaction: what the kind made and the
    finished run commit together, so running it again (a retried activity) finds it finished
    and does nothing. ``actor`` is who asked (the runner, or a person running it now)."""
    run = await session.scalar(
        select(ScheduledTaskRun).where(ScheduledTaskRun.id == run_id).with_for_update()
    )
    if run is None:
        raise not_found("scheduled task run")
    if run.status != "pending":
        return run
    task = await session.get(ScheduledTask, run.task_id, with_for_update=True)
    assert task is not None  # noqa: S101 (the run's foreign key)
    found = kinds.kind_of(task.kind)
    moment = now or datetime.now(UTC)
    run.started_at = moment
    held: Refusal | None = None
    if run.trigger == "schedule" and (task.removed_at is not None or task.status != "active"):
        word = "removed" if task.removed_at is not None else "paused"
        held = Refusal(f"task_{word}", f"The task was {word} before it ran.")
    held = held or await _held(session, run.organization_id, task, found)
    # A plan without autopilot (pay as you go) runs work only when a person asks.
    if (
        held is None
        and run.trigger == "schedule"
        and await features.missing(session, run.organization_id, "autopilot") is not None
    ):
        held = Refusal("plan_no_autopilot", "The plan has no scheduled work, so it did not run.")
    if held is not None:
        _finish(run, "skipped", moment, refusal=held)
    else:
        person = await _runs_as(session, task, found)
        if isinstance(person, Refusal):
            _finish(run, "skipped", moment, refusal=person)
            if task.status == "active" and task.removed_at is None:
                _set_paused(task, f"{person.reason} Paused until someone resumes it.", None, moment)
                await session.flush()
                await audit.record(
                    session,
                    system(run.organization_id),
                    PAUSED,
                    "scheduled_task",
                    task.id,
                    {"brand_id": str(task.brand_id), "reason": person.code, "run_id": str(run.id)},
                )
        else:
            await _run_kind(session, person, found, task, run, moment)
    task.last_run_at = moment
    await session.flush()
    await _audit_finished(session, actor, task, run)
    return run


async def _run_kind(
    session: AsyncSession,
    person: OrgContext,
    found: Kind,
    task: ScheduledTask,
    run: ScheduledTaskRun,
    moment: datetime,
) -> None:
    today = cadence.local_date(run.scheduled_for, task.timezone)
    try:
        async with session.begin_nested():
            outcome = await found.run(RunContext(session, person, task, run, today))
    except ProblemError as problem:
        status = "skipped" if problem.code in found.nothing_to_do else "failed"
        _finish(run, status, moment, refusal=Refusal(problem.code[:40], kinds.refusal(problem)))
    else:
        _finish(run, "succeeded", moment, outcome=outcome)


async def _audit_finished(
    session: AsyncSession, actor: OrgContext, task: ScheduledTask, run: ScheduledTaskRun
) -> None:
    await audit.record(
        session,
        actor,
        RUN_FINISHED,
        "scheduled_task_run",
        run.id,
        {
            "task_id": str(task.id),
            "kind": task.kind,
            "trigger": run.trigger,
            "status": run.status,
            "reason_code": run.reason_code,
            "as_user_id": str(run.as_user_id),
            "result_ref": (
                {"type": run.result_ref_type, "id": str(run.result_ref_id)}
                if run.result_ref_id is not None
                else None
            ),
        },
    )


async def fail(
    session: AsyncSession, run_id: UUID, *, now: datetime | None = None
) -> ScheduledTaskRun | None:
    """After the runner gave up on a run (its retries failed): failed with a safe reason."""
    run = await session.scalar(
        select(ScheduledTaskRun).where(ScheduledTaskRun.id == run_id).with_for_update()
    )
    if run is None or run.status != "pending":
        return run
    moment = now or datetime.now(UTC)
    run.started_at = run.started_at or moment
    _finish(run, "failed", moment, refusal=Refusal("run_error", RUN_ERROR))
    await session.flush()
    task = await session.get(ScheduledTask, run.task_id)
    assert task is not None  # noqa: S101 (the run's foreign key)
    await _audit_finished(session, system(run.organization_id), task, run)
    return run
