"""Temporal schedules this system relies on, created or brought up to date by
``python -m mos.cli schedules-bootstrap`` at deploy time (Temporal docs, "Schedules - Python
SDK", read 2026-12-13: https://docs.temporal.io/develop/python/schedules)."""

from dataclasses import replace as replace_dataclass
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
from mos.orchestration.types import (
    AUDIT_RETENTION_SCHEDULE_ID,
    AUDIT_VERIFY_SCHEDULE_ID,
    LEAD_HUNTS_SCHEDULE_ID,
    ORDER_READINGS_SCHEDULE_ID,
    RECOVERY_SCHEDULE_ID,
    SCHEDULED_TASKS_SCHEDULE_ID,
)
from mos.orchestration.workflows import (
    AUDIT_RETENTION_WORKFLOW,
    AUDIT_VERIFY_WORKFLOW,
    LEAD_HUNTS_WORKFLOW,
    ORDER_READINGS_WORKFLOW,
    RECOVERY_WORKFLOW,
    SCHEDULED_TASKS_WORKFLOW,
)


def schedule_id(settings: Settings, name: str) -> str:
    """Prefixed like task queues, so environments sharing a namespace stay apart."""
    return f"{settings.temporal_task_queue_prefix}-{name}"


def audit_verify_schedule(settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            AUDIT_VERIFY_WORKFLOW,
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


def audit_retention_schedule(settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            AUDIT_RETENTION_WORKFLOW,
            id=schedule_id(settings, AUDIT_RETENTION_SCHEDULE_ID),
            task_queue=task_queue(settings, "orchestration"),
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(days=1))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
        state=ScheduleState(
            note="Removes deleted organizations' audit logs ten years after the purge"
        ),
    )


def scheduled_tasks_schedule(settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            SCHEDULED_TASKS_WORKFLOW,
            id=schedule_id(settings, SCHEDULED_TASKS_SCHEDULE_ID),
            task_queue=task_queue(settings, "orchestration"),
        ),
        spec=ScheduleSpec(
            intervals=[
                ScheduleIntervalSpec(
                    every=timedelta(minutes=settings.scheduled_tasks_interval_minutes)
                )
            ]
        ),
        # Still running the tasks due when the next look is due: skip the new one.
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
        state=ScheduleState(note="Runs the scheduled tasks people set up (mos.scheduled_tasks)"),
    )


def recovery_schedule(settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            RECOVERY_WORKFLOW,
            id=schedule_id(settings, RECOVERY_SCHEDULE_ID),
            task_queue=task_queue(settings, "orchestration"),
        ),
        spec=ScheduleSpec(
            intervals=[
                ScheduleIntervalSpec(every=timedelta(minutes=settings.recovery_interval_minutes))
            ]
        ),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
        state=ScheduleState(note="Sends due booking follow-ups (mos.recovery.sending)"),
    )


def order_readings_schedule(settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            ORDER_READINGS_WORKFLOW,
            id=schedule_id(settings, ORDER_READINGS_SCHEDULE_ID),
            task_queue=task_queue(settings, "orchestration"),
        ),
        spec=ScheduleSpec(
            intervals=[
                ScheduleIntervalSpec(every=timedelta(hours=settings.order_readings_interval_hours))
            ]
        ),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
        state=ScheduleState(
            note="Daily readings of the brands' own orders for Results (mos.measurement.orders)"
        ),
    )


def lead_hunts_schedule(settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            LEAD_HUNTS_WORKFLOW,
            id=schedule_id(settings, LEAD_HUNTS_SCHEDULE_ID),
            task_queue=task_queue(settings, "orchestration"),
        ),
        spec=ScheduleSpec(
            intervals=[
                ScheduleIntervalSpec(every=timedelta(minutes=settings.lead_hunts_interval_minutes))
            ]
        ),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
        state=ScheduleState(note="Lead Hunter: new leads and follow-up alerts (mos.leads.hunter)"),
    )


async def ensure_schedules(client: Client, settings: Settings) -> list[str]:
    """Creates each schedule, or replaces an existing one's definition. Returns their ids.
    A schedule an operator paused stays paused, with their note (t2-06): only its spec,
    action and policy are replaced."""
    wanted = {
        schedule_id(settings, AUDIT_VERIFY_SCHEDULE_ID): audit_verify_schedule(settings),
        schedule_id(settings, AUDIT_RETENTION_SCHEDULE_ID): audit_retention_schedule(settings),
        schedule_id(settings, SCHEDULED_TASKS_SCHEDULE_ID): scheduled_tasks_schedule(settings),
        schedule_id(settings, RECOVERY_SCHEDULE_ID): recovery_schedule(settings),
        schedule_id(settings, ORDER_READINGS_SCHEDULE_ID): order_readings_schedule(settings),
        schedule_id(settings, LEAD_HUNTS_SCHEDULE_ID): lead_hunts_schedule(settings),
    }
    for sid, schedule in wanted.items():
        try:
            await client.create_schedule(sid, schedule)
        except ScheduleAlreadyRunningError:

            def replace(
                found: ScheduleUpdateInput, schedule: Schedule = schedule
            ) -> ScheduleUpdate:
                now = found.description.schedule.state
                if now.paused:
                    schedule = replace_dataclass(
                        schedule,
                        state=replace_dataclass(schedule.state, paused=True, note=now.note),
                    )
                return ScheduleUpdate(schedule=schedule)

            await client.get_schedule_handle(sid).update(replace)
    return sorted(wanted)
