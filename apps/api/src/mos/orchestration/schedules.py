"""Temporal schedules this system relies on, created or brought up to date by
``python -m mos.cli schedules-bootstrap`` at deploy time (Temporal docs, "Schedules - Python
SDK", read 2026-12-13: https://docs.temporal.io/develop/python/schedules)."""

from datetime import timedelta

from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleIntervalSpec,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleSpec,
    ScheduleState,
    ScheduleUpdate,
    ScheduleUpdateInput,
)

from mos.core.config import Settings
from mos.orchestration.queues import task_queue
from mos.orchestration.types import AUDIT_VERIFY_SCHEDULE_ID
from mos.orchestration.workflows import AuditChainVerifyWorkflow


def schedule_id(settings: Settings, name: str) -> str:
    """Prefixed like task queues, so environments sharing a namespace stay apart."""
    return f"{settings.temporal_task_queue_prefix}-{name}"


def audit_verify_schedule(settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            AuditChainVerifyWorkflow.run,
            id=schedule_id(settings, AUDIT_VERIFY_SCHEDULE_ID),
            task_queue=task_queue(settings, "orchestration"),
        ),
        spec=ScheduleSpec(
            intervals=[
                ScheduleIntervalSpec(every=timedelta(hours=settings.audit_verify_interval_hours))
            ]
        ),
        # A check still running when the next is due: skip the new one.
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
        state=ScheduleState(note="Audit chain verification (backlog 1.2.6)"),
    )


async def ensure_schedules(client: Client, settings: Settings) -> list[str]:
    """Creates each schedule, or replaces an existing one's definition. Returns their ids."""
    wanted = {schedule_id(settings, AUDIT_VERIFY_SCHEDULE_ID): audit_verify_schedule(settings)}
    for sid, schedule in wanted.items():
        try:
            await client.create_schedule(sid, schedule)
        except ScheduleAlreadyRunningError:

            def replace(_: ScheduleUpdateInput, schedule: Schedule = schedule) -> ScheduleUpdate:
                return ScheduleUpdate(schedule=schedule)

            await client.get_schedule_handle(sid).update(replace)
    return sorted(wanted)
