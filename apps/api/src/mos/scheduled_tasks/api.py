"""The public interface of scheduled tasks, for the HTTP routes, the runner and the chat
assistant. Every function takes a session in a tenant transaction (``tenant_session``) and,
where something changes, the ``OrgContext`` of the person acting; permissions are checked
here in code, not by the caller:

- ``create(session, ctx, brand_id, kind=..., params=..., cadence_name=..., time_of_day=...,
  timezone=None, weekday=None, day_of_month=None, title=None, realm=None)``: needs the kind's
  permission and the brand; at most ``MAX_ACTIVE`` active tasks per brand.
- ``update``: changes the schedule, parameters and name (not the kind or who it runs as).
- ``pause``, ``resume``, ``remove``, ``run_now``, ``update``: the kind's permission, and for
  a task that someone else made, what the kind asks for that (``Kind.others``; ``can_manage_task``).
- ``list_tasks``, ``get``, ``runs_of``, ``list_reports``, ``get_report``: reads; the caller
  checks read permission (``brand.read`` for tasks, ``analytics.read`` for reports).
- ``catalogue()``: the kinds with their parameters' JSON schema and the permission each needs;
  ``can_manage(ctx, brand_id, kind)`` says whether this person may set one up.
"""

from typing import Any

from mos.scheduled_tasks import kinds
from mos.scheduled_tasks.cadence import CADENCES, Schedule, describe, next_run
from mos.scheduled_tasks.kinds import CATALOGUE, Kind, kind_of
from mos.scheduled_tasks.models import ResultsReport, ScheduledTask, ScheduledTaskRun
from mos.scheduled_tasks.service import (
    MAX_ACTIVE,
    MAX_LIST,
    can_manage,
    can_manage_task,
    claim,
    create,
    due_orgs,
    execute,
    fail,
    get,
    get_report,
    list_reports,
    list_tasks,
    pause,
    remove,
    resume,
    run_now,
    runs_of,
    schedule_of,
    update,
)


def catalogue() -> list[Kind]:
    return [CATALOGUE[k] for k in sorted(CATALOGUE)]


def kind_available(kind: Kind) -> bool:
    """Whether this deployment can do this kind at all (the approval digest needs the
    deployment's notice sender)."""
    return kinds.available(kind)


def can_send_notices(channel: str) -> bool:
    """Whether the deployment can send its own notices on a channel (email, whatsapp)."""
    return kinds.can_send(channel)


def params_schema(kind: Kind) -> dict[str, Any]:
    return kind.params.model_json_schema()


def schedule_text(task: ScheduledTask) -> str:
    """When it runs, in words: "every Monday at 09:00 (Asia/Kolkata)"."""
    return describe(schedule_of(task))


__all__ = [
    "CADENCES",
    "MAX_ACTIVE",
    "MAX_LIST",
    "Kind",
    "ResultsReport",
    "Schedule",
    "ScheduledTask",
    "ScheduledTaskRun",
    "can_manage",
    "can_manage_task",
    "can_send_notices",
    "catalogue",
    "claim",
    "create",
    "describe",
    "due_orgs",
    "execute",
    "fail",
    "get",
    "get_report",
    "kind_available",
    "kind_of",
    "list_reports",
    "list_tasks",
    "next_run",
    "params_schema",
    "pause",
    "remove",
    "resume",
    "run_now",
    "runs_of",
    "schedule_text",
    "update",
]
