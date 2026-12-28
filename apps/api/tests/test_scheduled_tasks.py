"""Scheduled tasks and saved results reports (``mos.scheduled_tasks``): a person sets up
routine work for a brand, and the runner does it once per due time as that person, with that
person's permissions when it runs. Reports keep the envelopes measurement computed, missing
values unavailable with their reason; demo reports never mix with live ones."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.data_rights import deletion, exports
from mos.governance import service as governance
from mos.iam.models import Membership
from mos.outbox.models import OutboxEvent
from mos.research.models import ResearchQuestion
from mos.scheduled_tasks import api as scheduled
from mos.scheduled_tasks import cadence
from mos.scheduled_tasks import service as scheduled_service
from mos.scheduled_tasks.models import ResultsReport, ScheduledTask, ScheduledTaskRun
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, new_sub, user_id_of
from tests.test_research import add_source, reference
from tests.test_research import brand as new_brand
from tests.test_search_query_reports import synced
from tests.test_trends import weeks

pytestmark = pytest.mark.integration

Maker = Any


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def base(b: dict[str, str]) -> str:
    return f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"


def system(b: dict[str, str]) -> OrgContext:
    return OrgContext(UUID(b["org"]), "system", None)


async def person(client: AsyncClient, b: dict[str, str], sub: str) -> OrgContext:
    user = await user_id_of(client, sub)
    return OrgContext(UUID(b["org"]), "user", user, user)


WEEKLY_REPORT: dict[str, Any] = {
    "kind": "results_report",
    "params": {"kpis": ["impressions", "ctr", "engaged_sessions"]},
    "cadence": "weekly",
    "weekday": 1,
    "time_of_day": "09:00",
}
TREND_CHECK: dict[str, Any] = {"kind": "trend_check", "cadence": "daily", "time_of_day": "07:30"}


async def create(
    client: AsyncClient, b: dict[str, str], sub: str, body: dict[str, Any], status: int = 201
) -> dict[str, Any]:
    r = await client.post(f"{base(b)}/scheduled-tasks", json=body, headers=auth(sub))
    assert r.status_code == status, r.text
    out: dict[str, Any] = r.json()
    return out


async def due_since(test_db: DbHandles, task_id: str, days: int) -> datetime:
    """Moves the task's next time into the past, as if ``days`` days went by: the next time
    its cadence gives after that day."""
    async with test_db.owner_engine.begin() as conn:
        row = (
            await conn.execute(select(ScheduledTask).where(ScheduledTask.id == UUID(task_id)))
        ).one()
        schedule = cadence.Schedule(
            row.cadence, row.time_of_day, row.timezone, row.weekday, row.day_of_month
        )
        when = cadence.next_run(schedule, datetime.now(UTC) - timedelta(days=days))
        await conn.execute(
            update(ScheduledTask).where(ScheduledTask.id == UUID(task_id)).values(next_run_at=when)
        )
    return when


async def run_due(
    test_db: DbHandles, b: dict[str, str], now: datetime | None = None
) -> list[ScheduledTaskRun]:
    """What the workflow does for one organization: claim, then run each claimed run."""
    ctx = system(b)
    async with tenant_session(ctx, test_db.app_maker) as s:
        ids = await scheduled.claim(s, now=now)
    done = []
    for run_id in ids:
        async with tenant_session(ctx, test_db.app_maker) as s:
            done.append(await scheduled.execute(s, ctx, run_id))
    return done


async def audits(test_db: DbHandles, org: str, action: str) -> list[AuditEvent]:
    """Read as the database owner (no RLS)."""
    async with AsyncSession(test_db.owner_engine) as s:
        rows = await s.scalars(
            select(AuditEvent)
            .where(AuditEvent.organization_id == UUID(org), AuditEvent.action == action)
            .order_by(AuditEvent.seq)
        )
        return list(rows)


async def measured_week(
    client: AsyncClient, b: dict[str, str], start: date, *, realm: str | None = None
) -> None:
    """Impressions and clicks on every day of the week from ``start``."""
    fields: dict[str, Any] = {"kind": "manual", "name": f"Export {new_sub()}", "channel": "meta"}
    if realm is not None:
        fields["data_realm"] = realm
    made = await client.post(
        f"{base(b)}/measurement/sources", json=fields, headers=auth(b["owner"])
    )
    assert made.status_code == 201, made.text
    days = [start + timedelta(days=n) for n in range(7)]
    observations = [
        {
            "metric_key": metric,
            "period_start": str(d),
            "period_end": str(d),
            "grain": "day",
            "value": value,
        }
        for d in days
        for metric, value in (("impressions", 1000), ("clicks", 25))
    ]
    up = await client.post(
        f"{base(b)}/measurement/sources/{made.json()['id']}/sync-runs",
        json={
            "idempotency_key": f"run-{new_sub()}",
            "window_start": str(days[0]),
            "window_end": str(days[-1]),
            "observations": observations,
        },
        headers=auth(b["owner"]),
    )
    assert up.status_code == 201, up.text


# --- results reports -----------------------------------------------------------------------


async def test_a_weekly_results_report_keeps_what_measurement_computed(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await new_brand(client)
    task = await create(client, b, b["owner"], WEEKLY_REPORT)
    assert (task["title"], task["status"], task["kind_name"]) == (
        "Weekly results report",
        "active",
        "Results report",
    )
    assert task["timezone"] == "Asia/Kolkata"  # the brand's
    assert task["schedule"] == "every Monday at 09:00 (Asia/Kolkata)"
    assert (task["permission"], task["can_manage"], task["data_realm"]) == (
        "analytics.read",
        True,
        "live",
    )
    first = datetime.fromisoformat(task["next_run_at"])
    assert first > datetime.now(UTC)
    assert first.astimezone(cadence.zone("Asia/Kolkata")).isoweekday() == 1

    due = await due_since(test_db, task["id"], 10)
    start, end = cadence.last_full_period("week", cadence.local_date(due, "Asia/Kolkata"))
    await measured_week(client, b, start)

    (run,) = await run_due(test_db, b)
    assert (run.status, run.trigger, run.scheduled_for) == ("succeeded", "schedule", due)
    assert run.result_ref_type == "results_report"
    assert run.result == (
        f"Saved the results report for {start.day} {start:%B %Y} to {end.day} {end:%B %Y} "
        "(3 numbers, 1 unavailable)."
    )
    # Once per due time: running it again, or looking again, does nothing.
    async with tenant_session(system(b), test_db.app_maker) as s:
        again = await scheduled.execute(s, system(b), run.id)
        assert (again.id, again.status) == (run.id, "succeeded")
    assert await run_due(test_db, b) == []

    detail = (
        await client.get(f"{base(b)}/scheduled-tasks/{task['id']}", headers=auth(b["owner"]))
    ).json()
    assert datetime.fromisoformat(detail["next_run_at"]) > datetime.now(UTC)
    assert detail["last_run_at"] is not None
    assert [r["status"] for r in detail["runs"]] == ["succeeded"]

    reports = (await client.get(f"{base(b)}/results-reports", headers=auth(b["owner"]))).json()
    assert [r["id"] for r in reports] == [str(run.result_ref_id)]
    report = (
        await client.get(f"{base(b)}/results-reports/{run.result_ref_id}", headers=auth(b["owner"]))
    ).json()
    assert (report["period"], report["period_start"], report["period_end"]) == (
        "week",
        str(start),
        str(end),
    )
    assert (report["task_id"], report["run_id"]) == (task["id"], str(run.id))
    assert report["data_realm"] == "live"
    assert report["provisional"] is False
    impressions, ctr, engaged = report["kpis"]
    assert (impressions["kpi"], impressions["status"], impressions["value"]) == (
        "impressions",
        "ok",
        "7000",
    )
    assert impressions["classification"] == "measured"
    assert impressions["calculation_id"] is not None
    assert impressions["period"] == [str(start), str(end)]
    assert (ctr["status"], ctr["value"], ctr["classification"]) == ("ok", "2.50", "calculated")
    # Missing is not zero.
    assert (engaged["status"], engaged["value"], engaged["classification"]) == (
        "unavailable",
        None,
        "unavailable",
    )
    assert engaged["reason"]
    assert report["summary"] == (
        f"Results for {start.day} {start:%B %Y} to {end.day} {end:%B %Y}: 3 numbers, "
        "2 with a value, 1 unavailable."
    )
    # Each number is the calculation measurement stored, with its provenance.
    explained = await client.get(
        f"{base(b)}/measurement/calculations/{impressions['calculation_id']}/explain",
        headers=auth(b["owner"]),
    )
    assert explained.status_code == 200, explained.text
    assert len(explained.json()["observations"]) == 7

    assert len(await audits(test_db, b["org"], "scheduled_task.created")) == 1
    assert len(await audits(test_db, b["org"], "scheduled_task.run_finished")) == 1
    (saved,) = await audits(test_db, b["org"], "scheduled_task.report_saved")
    assert (saved.actor_type, saved.actor_id) == ("user", await user_id_of(client, b["owner"]))
    assert len(await audits(test_db, b["org"], "measurement.calculation.created")) == 3
    # A report is a snapshot: the app cannot change it.
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(system(b), test_db.app_maker) as s:
            await s.execute(update(ResultsReport).values(summary="changed"))


async def test_without_kpis_named_the_objectives_kpis_or_the_defaults_are_used_and_demo_stays_demo(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await new_brand(client)
    live = await create(
        client, b, b["owner"], {**WEEKLY_REPORT, "params": {}, "title": "Monday numbers"}
    )
    demo = await create(client, b, b["owner"], {**WEEKLY_REPORT, "params": {}, "realm": "demo"})
    assert (live["title"], live["params"]) == ("Monday numbers", {"kpis": [], "period": None})
    due = await due_since(test_db, live["id"], 10)
    await due_since(test_db, demo["id"], 10)
    start, _ = cadence.last_full_period("week", cadence.local_date(due, "Asia/Kolkata"))
    await measured_week(client, b, start)  # live numbers only

    runs = {r.task_id: r for r in await run_due(test_db, b)}
    async with tenant_session(system(b), test_db.app_maker) as s:
        live_report = await scheduled.get_report(
            s,
            UUID(b["brand"]),
            runs[UUID(live["id"])].result_ref_id,  # type: ignore[arg-type]
        )
        demo_report = await scheduled.get_report(
            s,
            UUID(b["brand"]),
            runs[UUID(demo["id"])].result_ref_id,  # type: ignore[arg-type]
        )
    assert live_report.kpi_keys == ["impressions", "er_impressions", "engaged_sessions"]
    assert live_report.kpi_values[0]["status"] == "ok"
    assert live_report.kpi_values[0]["data_realm"] == "live"
    assert demo_report.data_realm == "demo"
    # The live numbers never reach the demo report.
    assert [v["status"] for v in demo_report.kpi_values] == ["unavailable"] * 3
    listed = await client.get(
        f"{base(b)}/results-reports", params={"realm": "demo"}, headers=auth(b["owner"])
    )
    assert [r["id"] for r in listed.json()] == [str(demo_report.id)]


# --- the runner ----------------------------------------------------------------------------


async def test_a_run_happens_once_per_due_time(client: AsyncClient, test_db: DbHandles) -> None:
    b = await new_brand(client)
    # Daily, half a day from now, so it is not due again during the test.
    later_today = datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(hours=12)
    task = await create(
        client,
        b,
        b["owner"],
        {
            **WEEKLY_REPORT,
            "cadence": "daily",
            "weekday": None,
            "time_of_day": f"{later_today:%H:%M}",
        },
    )
    # Due for ten days while nothing ran: one run, for the first time it was due.
    due = await due_since(test_db, task["id"], 10)
    async with test_db.app_maker() as s, s.begin():
        assert UUID(b["org"]) in await scheduled.due_orgs(s, limit=10_000)
        # The app role still sees no rows without an organization.
        assert await s.scalar(select(func.count()).select_from(ScheduledTask)) == 0

    # Two runners at once: the second skips the task the first holds.
    ctx = system(b)
    async with tenant_session(ctx, test_db.app_maker) as first:
        claimed = await scheduled.claim(first)
        async with tenant_session(ctx, test_db.app_maker) as second:
            assert await scheduled.claim(second) == []
    assert len(claimed) == 1
    async with tenant_session(ctx, test_db.app_maker) as s:
        run = await s.get(ScheduledTaskRun, claimed[0])
        assert run is not None
        assert (run.status, run.scheduled_for) == ("pending", due)
        row = await s.get(ScheduledTask, UUID(task["id"]))
        assert row is not None
        assert row.next_run_at > datetime.now(UTC)
        assert row.next_run_at - datetime.now(UTC) <= timedelta(days=1)
    async with tenant_session(ctx, test_db.app_maker) as s:
        assert await scheduled.claim(s) == []

    # The database keeps one run per task and due time.
    with pytest.raises(IntegrityError):
        async with tenant_session(ctx, test_db.app_maker) as s:
            s.add(
                ScheduledTaskRun(
                    organization_id=UUID(b["org"]),
                    brand_id=UUID(b["brand"]),
                    task_id=UUID(task["id"]),
                    trigger="schedule",
                    scheduled_for=due,
                    as_user_id=await user_id_of(client, b["owner"]),
                    status="pending",
                    result_data={},
                )
            )
            await s.flush()

    # A runner that stopped after claiming: the pending run is picked up again later.
    later = datetime.now(UTC) + scheduled_service.STRANDED + timedelta(minutes=1)
    async with tenant_session(ctx, test_db.app_maker) as s:
        assert await scheduled.claim(s, now=later) == [claimed[0]]
    async with tenant_session(ctx, test_db.app_maker) as s:
        done = await scheduled.execute(s, ctx, claimed[0])
        assert done.status == "succeeded"
    async with tenant_session(ctx, test_db.app_maker) as s:
        assert await scheduled.claim(s, now=later) == []
    # A finished run never changes.
    with pytest.raises(DBAPIError, match="does not change"):
        async with tenant_session(ctx, test_db.app_maker) as s:
            await s.execute(
                update(ScheduledTaskRun)
                .where(ScheduledTaskRun.id == claimed[0])
                .values(result="rewritten")
            )
    # Failing it after it finished changes nothing.
    async with tenant_session(ctx, test_db.app_maker) as s:
        kept = await scheduled.fail(s, claimed[0])
        assert kept is not None
        assert kept.status == "succeeded"


async def test_a_run_whose_person_lost_access_is_skipped_and_the_task_paused(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await new_brand(client)
    owner_id = await user_id_of(client, b["owner"])
    marketer, membership = await add_member(test_db, UUID(b["org"]), owner_id, "marketer")
    analyst, analyst_membership = await add_member(test_db, UUID(b["org"]), owner_id, "analyst")
    trend = await create(client, b, marketer, TREND_CHECK)
    report = await create(client, b, analyst, WEEKLY_REPORT)
    assert trend["permission"] == "knowledge.write"

    # The marketer becomes a viewer (no knowledge.write); the analyst leaves.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            update(Membership).where(Membership.id == membership).values(role="viewer")
        )
        await conn.execute(
            update(Membership).where(Membership.id == analyst_membership).values(status="revoked")
        )
    await due_since(test_db, trend["id"], 2)
    await due_since(test_db, report["id"], 10)
    runs = {str(r.task_id): r for r in await run_due(test_db, b)}
    assert (runs[trend["id"]].status, runs[trend["id"]].reason_code) == (
        "skipped",
        "permission_lost",
    )
    assert runs[trend["id"]].reason == (
        "The person it runs as may no longer change the knowledge library."
    )
    assert (runs[report["id"]].status, runs[report["id"]].reason_code) == (
        "skipped",
        "member_removed",
    )
    paused = (
        await client.get(f"{base(b)}/scheduled-tasks/{trend['id']}", headers=auth(b["owner"]))
    ).json()
    assert (paused["status"], paused["paused_by"]) == ("paused", None)
    assert paused["paused_reason"] == (
        "The person it runs as may no longer change the knowledge library. "
        "Paused until someone resumes it."
    )
    by_runner = await audits(test_db, b["org"], "scheduled_task.paused")
    assert {(e.actor_type, e.data["reason"]) for e in by_runner} == {
        ("system", "permission_lost"),
        ("system", "member_removed"),
    }
    # Nothing ran as them: no trend detection, no report.
    assert await audits(test_db, b["org"], "research.trends_detected") == []
    async with tenant_session(system(b), test_db.app_maker) as s:
        assert await scheduled.list_reports(s, UUID(b["brand"])) == []
    # Paused tasks are not claimed.
    assert await run_due(test_db, b) == []

    # Resuming is refused while the person it runs as still cannot do it.
    refused = await client.post(
        f"{base(b)}/scheduled-tasks/{trend['id']}/resume", headers=auth(b["owner"])
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "permission_lost")
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            update(Membership).where(Membership.id == membership).values(role="marketer")
        )
    resumed = await client.post(
        f"{base(b)}/scheduled-tasks/{trend['id']}/resume", headers=auth(b["owner"])
    )
    assert resumed.status_code == 200, resumed.text
    assert (resumed.json()["status"], resumed.json()["paused_reason"]) == ("active", None)
    assert datetime.fromisoformat(resumed.json()["next_run_at"]) > datetime.now(UTC)


async def test_paused_suspended_or_deleting_organizations_run_nothing(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await new_brand(client)
    owner = await person(client, b, b["owner"])
    task = await create(client, b, b["owner"], WEEKLY_REPORT)
    weeks_ago = iter(range(45, 3, -7))  # each look is due a week later than the one before

    for scope, brand_id, key, code_reason in (
        ("org", None, None, "Work is paused for the whole organization, so it did not run."),
        ("brand", UUID(b["brand"]), None, "Work is paused for this brand, so it did not run."),
        (
            "department",
            None,
            "analytics",
            "Work is paused for this kind of task's department, so it did not run.",
        ),
    ):
        async with tenant_session(owner, test_db.app_maker) as s:
            switch, _ = await governance.pause(
                s, owner, scope_type=scope, brand_id=brand_id, scope_key=key, reason="hold"
            )
        await due_since(test_db, task["id"], next(weeks_ago))
        (run,) = await run_due(test_db, b)
        assert (run.status, run.reason_code, run.reason) == ("skipped", "paused", code_reason)
        async with tenant_session(owner, test_db.app_maker) as s:
            await governance.release(s, owner, switch.id, None)
    # A pause of another department does not stop it.
    async with tenant_session(owner, test_db.app_maker) as s:
        await governance.pause(
            s, owner, scope_type="department", brand_id=None, scope_key="paid_media", reason="x"
        )
    await due_since(test_db, task["id"], next(weeks_ago))
    (run,) = await run_due(test_db, b)
    assert run.status == "succeeded"
    detail = (
        await client.get(f"{base(b)}/scheduled-tasks/{task['id']}", headers=auth(b["owner"]))
    ).json()
    assert detail["status"] == "active"  # a governance pause skips runs, it does not pause tasks

    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET status = 'suspended' WHERE id = :o"), {"o": b["org"]}
        )
    await due_since(test_db, task["id"], next(weeks_ago))
    (run,) = await run_due(test_db, b)
    assert (run.status, run.reason_code) == ("skipped", "organization_inactive")
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET status = 'active' WHERE id = :o"), {"o": b["org"]}
        )

    scheduled_deletion = await client.post(
        f"/api/v1/orgs/{b['org']}/deletion",
        json={"confirm_name": f"Org {b['owner']}"},
        headers=auth(b["owner"], mfa=True),
    )
    assert scheduled_deletion.status_code == 201, scheduled_deletion.text
    await due_since(test_db, task["id"], next(weeks_ago))
    (run,) = await run_due(test_db, b)
    assert (run.status, run.reason_code, run.reason) == (
        "skipped",
        "organization_deleting",
        "The organization is being deleted, so it did not run.",
    )


# --- kinds ---------------------------------------------------------------------------------


async def test_trend_checks_and_research_questions_run_as_their_kinds(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await new_brand(client)
    trend = await create(client, b, b["owner"], TREND_CHECK)
    question = await create(
        client,
        b,
        b["owner"],
        {
            "kind": "research_question",
            "params": {"question": "  What are   competitors offering for monsoon trips? "},
            "cadence": "monthly",
            "day_of_month": 1,
            "time_of_day": "08:00",
        },
    )
    assert question["title"] == "Research: What are competitors offering for monsoon trips?"
    assert question["params"] == {"question": "What are competitors offering for monsoon trips?"}
    # Each look is due later than the one before (a due time runs once).
    trend_days = iter((6, 5, 4))
    question_days = iter((180, 148, 116, 84, 52))

    # Nothing to read yet: the trend check is skipped (unavailable, not zero); the question
    # fails with the researcher's refusal.
    await due_since(test_db, trend["id"], next(trend_days))
    await due_since(test_db, question["id"], next(question_days))
    runs = {str(r.task_id): r for r in await run_due(test_db, b)}
    assert (runs[trend["id"]].status, runs[trend["id"]].reason_code) == (
        "skipped",
        "no_query_data",
    )
    assert runs[trend["id"]].reason == "There are no Search Console query rows for this brand"
    assert (runs[question["id"]].status, runs[question["id"]].reason_code) == (
        "failed",
        "no_sources",
    )

    await synced(test_db, s3_store, b, weeks())
    await add_source(client, b, reference())
    await due_since(test_db, trend["id"], next(trend_days))
    await due_since(test_db, question["id"], next(question_days))
    runs = {str(r.task_id): r for r in await run_due(test_db, b)}
    found = runs[trend["id"]]
    assert found.status == "succeeded"
    assert found.result == (
        "Checked the brand's searches from 1 October 2026 to 14 October 2026: 3 new trends "
        "(2 rising, 1 emerging), 0 found before."
    )
    # Without search terms the brand's own search counts too.
    assert len(found.result_data["trend_ids"]) == 3
    asked = runs[question["id"]]
    assert (asked.status, asked.result_ref_type) == ("succeeded", "research_question")
    async with tenant_session(system(b), test_db.app_maker) as s:
        row = await s.get(ResearchQuestion, asked.result_ref_id)
        assert row is not None
        assert (row.question, row.status, row.agent_key) == (
            "What are competitors offering for monsoon trips?",
            "requested",
            "d2.market_researcher",
        )
        assert row.requested_by == await user_id_of(client, b["owner"])
        events = await s.scalars(
            select(OutboxEvent.event_type).where(OutboxEvent.entity_id == row.id)
        )
        assert list(events) == ["research.question_asked"]

    # The same window again: nothing new.
    await due_since(test_db, trend["id"], next(trend_days))
    (again,) = await run_due(test_db, b)
    assert (again.status, again.result_data["trend_ids"], again.result_data["unchanged"]) == (
        "succeeded",
        [],
        3,
    )
    # Three questions researched at once at most: the fourth run waits for the next time.
    for _ in range(2):
        await due_since(test_db, question["id"], next(question_days))
        (more,) = await run_due(test_db, b)
        assert more.status == "succeeded"
    await due_since(test_db, question["id"], next(question_days))
    (waiting,) = await run_due(test_db, b)
    assert (waiting.status, waiting.reason_code) == ("skipped", "too_many_questions")


# --- people and permissions ------------------------------------------------------------------


async def test_the_kind_s_permission_decides_who_manages_a_task(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await new_brand(client)
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    elsewhere, _ = await add_member(
        test_db, UUID(b["org"]), owner_id, "marketer", brand_ids=[UUID(int=1)]
    )
    trend = await create(client, b, b["owner"], TREND_CHECK)

    kinds = (await client.get(f"{base(b)}/scheduled-task-kinds", headers=auth(viewer))).json()
    assert {k["key"]: k["can_manage"] for k in kinds} == {
        "ai_search_check": False,
        "approval_digest": False,
        # A person's own morning email: anyone who may read results.
        "daily_grow": True,
        "research_question": False,
        "results_report": True,
        "trend_check": False,
        "weekly_review": True,
    }
    report = next(k for k in kinds if k["key"] == "results_report")
    assert report["params_schema"]["properties"]["kpis"]["maxItems"] == 12
    # A viewer reads tasks and may set up a results report or a weekly review
    # (analytics.read), nothing else.
    listed = (await client.get(f"{base(b)}/scheduled-tasks", headers=auth(viewer))).json()
    assert [(t["id"], t["can_manage"]) for t in listed] == [(trend["id"], False)]
    mine = await create(client, b, viewer, WEEKLY_REPORT)
    assert mine["created_by"] == str(await user_id_of(client, viewer))
    refused = await create(client, b, viewer, TREND_CHECK, status=403)
    assert refused["detail"] == "requires 'knowledge.write'"
    for method, path, body in (
        ("POST", "pause", {"reason": "not now"}),
        ("POST", "resume", None),
        ("POST", "run", None),
        ("DELETE", "", None),
    ):
        r = await client.request(
            method,
            f"{base(b)}/scheduled-tasks/{trend['id']}/{path}".rstrip("/"),
            json=body,
            headers=auth(viewer),
        )
        assert r.status_code == 403, (path, r.text)
    # A member without the brand sees none of it.
    for path in ("scheduled-tasks", f"scheduled-tasks/{trend['id']}", "results-reports"):
        r = await client.get(f"{base(b)}/{path}", headers=auth(elsewhere))
        assert r.status_code == 404, (path, r.text)
    # The service checks permissions itself, for callers other than the routes.
    reader = await person(client, b, viewer)  # no permissions
    with pytest.raises(ProblemError, match="missing permission"):
        async with tenant_session(reader, test_db.app_maker) as s:
            await scheduled.create(
                s,
                reader,
                UUID(b["brand"]),
                kind="results_report",
                params={},
                cadence_name="daily",
                time_of_day=datetime(2026, 1, 1, 9).time(),
            )
    with pytest.raises(ProblemError, match="a person makes"):
        async with tenant_session(system(b), test_db.app_maker) as s:
            await scheduled.create(
                s,
                system(b),
                UUID(b["brand"]),
                kind="results_report",
                params={},
                cadence_name="daily",
                time_of_day=datetime(2026, 1, 1, 9).time(),
            )

    # Pause, resume and run now by someone with the permission.
    paused = await client.post(
        f"{base(b)}/scheduled-tasks/{trend['id']}/pause",
        json={"reason": "  Quiet   week "},
        headers=auth(b["owner"]),
    )
    assert (paused.json()["status"], paused.json()["paused_reason"]) == ("paused", "Quiet week")
    assert paused.json()["paused_by"] == str(owner_id)
    again = await client.post(
        f"{base(b)}/scheduled-tasks/{trend['id']}/pause",
        json={"reason": "x"},
        headers=auth(b["owner"]),
    )
    assert (again.status_code, again.json()["code"]) == (409, "task_paused")
    before = paused.json()["next_run_at"]
    ran = await client.post(
        f"{base(b)}/scheduled-tasks/{trend['id']}/run", headers=auth(b["owner"])
    )
    assert ran.status_code == 201, ran.text
    assert (ran.json()["trigger"], ran.json()["status"], ran.json()["reason_code"]) == (
        "manual",
        "skipped",
        "no_query_data",
    )
    detail = (
        await client.get(f"{base(b)}/scheduled-tasks/{trend['id']}", headers=auth(b["owner"]))
    ).json()
    assert (detail["next_run_at"], detail["status"]) == (before, "paused")
    (finished,) = [
        e
        for e in await audits(test_db, b["org"], "scheduled_task.run_finished")
        if e.data["trigger"] == "manual"
    ]
    assert (finished.actor_type, finished.actor_id) == ("user", owner_id)
    resumed = await client.post(
        f"{base(b)}/scheduled-tasks/{trend['id']}/resume", headers=auth(b["owner"])
    )
    assert resumed.json()["status"] == "active"
    assert len(await audits(test_db, b["org"], "scheduled_task.resumed")) == 1


async def test_a_removed_task_never_runs_and_keeps_its_history(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await new_brand(client)
    task = await create(client, b, b["owner"], WEEKLY_REPORT)
    await due_since(test_db, task["id"], 10)
    (run,) = await run_due(test_db, b)
    removed = await client.delete(
        f"{base(b)}/scheduled-tasks/{task['id']}", headers=auth(b["owner"])
    )
    assert removed.status_code == 204
    assert (
        await client.delete(f"{base(b)}/scheduled-tasks/{task['id']}", headers=auth(b["owner"]))
    ).status_code == 204
    assert (await client.get(f"{base(b)}/scheduled-tasks", headers=auth(b["owner"]))).json() == []
    kept = (
        await client.get(f"{base(b)}/scheduled-tasks/{task['id']}", headers=auth(b["owner"]))
    ).json()
    assert kept["removed_at"] is not None
    assert [r["id"] for r in kept["runs"]] == [str(run.id)]
    await due_since(test_db, task["id"], 10)
    assert await run_due(test_db, b) == []
    for path in ("pause", "resume", "run"):
        r = await client.post(
            f"{base(b)}/scheduled-tasks/{task['id']}/{path}",
            json={"reason": "x"} if path == "pause" else None,
            headers=auth(b["owner"]),
        )
        assert (r.status_code, r.json()["code"]) == (409, "task_removed"), path
    reports = (await client.get(f"{base(b)}/results-reports", headers=auth(b["owner"]))).json()
    assert [r["run_id"] for r in reports] == [str(run.id)]
    assert len(await audits(test_db, b["org"], "scheduled_task.removed")) == 1
    # The app role cannot delete them; the purge role can, after children (migration 0096).
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(system(b), test_db.app_maker) as s:
            await s.execute(text("DELETE FROM scheduled_task"))


async def test_schedules_are_checked_and_a_brand_has_at_most_twenty_active_tasks(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await new_brand(client)
    for body, code in (
        ({**WEEKLY_REPORT, "kind": "nonsense"}, "validation_failed"),
        ({**WEEKLY_REPORT, "params": {"kpis": ["no_such_kpi"]}}, "invalid_params"),
        ({**WEEKLY_REPORT, "params": {"kpis": ["ctr", "ctr"]}}, "invalid_params"),
        ({**WEEKLY_REPORT, "params": {"extra": 1}}, "invalid_params"),
        ({**WEEKLY_REPORT, "timezone": "Mars/Olympus"}, "invalid_timezone"),
        ({**WEEKLY_REPORT, "weekday": None}, "invalid_schedule"),
        ({**TREND_CHECK, "weekday": 3}, "invalid_schedule"),
        ({**TREND_CHECK, "cadence": "monthly", "day_of_month": 29}, "validation_failed"),
        ({**TREND_CHECK, "params": {"data_source_id": str(UUID(int=7))}}, "source_not_found"),
        (
            {**TREND_CHECK, "kind": "research_question", "params": {"question": " a "}},
            "invalid_params",
        ),
    ):
        r = await client.post(f"{base(b)}/scheduled-tasks", json=body, headers=auth(b["owner"]))
        assert (r.status_code, r.json()["code"]) == (422, code), (body, r.text)
    london = await create(client, b, b["owner"], {**TREND_CHECK, "timezone": "Europe/London"})
    assert london["schedule"] == "every day at 07:30 (Europe/London)"

    monkeypatch.setattr(scheduled_service, "MAX_ACTIVE", 2)
    second = await create(client, b, b["owner"], TREND_CHECK)
    full = await create(client, b, b["owner"], TREND_CHECK, status=409)
    assert full["code"] == "too_many_tasks"
    paused = await client.post(
        f"{base(b)}/scheduled-tasks/{second['id']}/pause",
        json={"reason": "room"},
        headers=auth(b["owner"]),
    )
    assert paused.status_code == 200
    await create(client, b, b["owner"], TREND_CHECK)
    refused = await client.post(
        f"{base(b)}/scheduled-tasks/{second['id']}/resume", headers=auth(b["owner"])
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "too_many_tasks")
    listed = await client.get(
        f"{base(b)}/scheduled-tasks", params={"status": "paused"}, headers=auth(b["owner"])
    )
    assert [t["id"] for t in listed.json()] == [second["id"]]


async def test_a_task_is_changed_in_place_by_who_may_manage_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await new_brand(client)
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    task = await create(client, b, b["owner"], WEEKLY_REPORT)
    await due_since(test_db, task["id"], 10)
    (run,) = await run_due(test_db, b)
    path = f"{base(b)}/scheduled-tasks/{task['id']}"
    monthly = {
        "cadence": "monthly",
        "day_of_month": 3,
        "time_of_day": "08:15",
        "timezone": "America/New_York",
        "params": {"kpis": ["impressions"], "period": "month"},
    }
    changed = await client.patch(path, json=monthly, headers=auth(b["owner"]))
    assert changed.status_code == 200, changed.text
    out = changed.json()
    assert (out["id"], out["kind"], out["created_by"], out["status"]) == (
        task["id"],
        "results_report",
        str(owner_id),
        "active",
    )
    assert out["schedule"] == "on day 3 of every month at 08:15 (America/New_York)"
    assert out["params"] == {"kpis": ["impressions"], "period": "month"}
    # The name the app made follows what it does; its runs stay with it.
    assert out["title"] != task["title"]
    nxt = datetime.fromisoformat(out["next_run_at"]).astimezone(ZoneInfo("America/New_York"))
    assert (nxt.day, nxt.hour, nxt.minute) == (3, 8, 15)
    detail = (await client.get(path, headers=auth(b["owner"]))).json()
    assert [r["id"] for r in detail["runs"]] == [str(run.id)]
    (event,) = await audits(test_db, b["org"], "scheduled_task.updated")
    assert (event.actor_id, event.data["params_changed"]) == (owner_id, True)
    assert event.data["schedule"] == out["schedule"]

    # A name the person gave is kept when only the schedule changes; params may stay as they are.
    named = await client.patch(
        path, json={**monthly, "title": "  Board   numbers "}, headers=auth(b["owner"])
    )
    assert named.json()["title"] == "Board numbers"
    kept = await client.patch(
        path,
        json={"cadence": "daily", "time_of_day": "06:00"},
        headers=auth(b["owner"]),
    )
    assert (kept.json()["title"], kept.json()["params"]) == ("Board numbers", out["params"])
    # Left out, the time zone is the brand's again.
    brand = (await client.get(base(b), headers=auth(b["owner"]))).json()
    assert kept.json()["timezone"] == brand["timezone"]

    # Checked as a new one is.
    for body, code in (
        ({**monthly, "timezone": "Mars/Olympus"}, "invalid_timezone"),
        ({**monthly, "day_of_month": None}, "invalid_schedule"),
        ({**monthly, "params": {"kpis": ["no_such_kpi"]}}, "invalid_params"),
        ({**monthly, "kind": "trend_check"}, "validation_failed"),
    ):
        r = await client.patch(path, json=body, headers=auth(b["owner"]))
        assert (r.status_code, r.json()["code"]) == (422, code), (body, r.text)
    # A viewer may not change the owner's report; a removed task is not changed.
    refused = await client.patch(path, json=monthly, headers=auth(viewer))
    assert refused.status_code == 403, refused.text
    paused = await client.post(f"{path}/pause", json={"reason": "x"}, headers=auth(b["owner"]))
    assert paused.status_code == 200
    still = await client.patch(path, json=monthly, headers=auth(b["owner"]))
    assert still.json()["status"] == "paused"
    assert (await client.delete(path, headers=auth(b["owner"]))).status_code == 204
    gone = await client.patch(path, json=monthly, headers=auth(b["owner"]))
    assert (gone.status_code, gone.json()["code"]) == (409, "task_removed")
    assert len(await audits(test_db, b["org"], "scheduled_task.updated")) == 4


# --- isolation -----------------------------------------------------------------------------


async def test_tasks_runs_and_reports_stay_inside_their_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    a = await new_brand(client)
    other = await new_brand(client)
    task = await create(client, a, a["owner"], WEEKLY_REPORT)
    await due_since(test_db, task["id"], 10)
    (run,) = await run_due(test_db, a)
    report_id = run.result_ref_id
    assert report_id is not None

    # Over HTTP: the other organization's owner sees nothing, by any path.
    for b_path in (
        f"/api/v1/orgs/{a['org']}/brands/{a['brand']}/scheduled-tasks",
        f"/api/v1/orgs/{a['org']}/brands/{a['brand']}/scheduled-tasks/{task['id']}",
        f"/api/v1/orgs/{a['org']}/brands/{a['brand']}/scheduled-tasks/{task['id']}/runs",
        f"/api/v1/orgs/{a['org']}/brands/{a['brand']}/results-reports",
        f"/api/v1/orgs/{a['org']}/brands/{a['brand']}/results-reports/{report_id}",
        f"/api/v1/orgs/{other['org']}/brands/{a['brand']}/scheduled-tasks",
        f"/api/v1/orgs/{other['org']}/brands/{a['brand']}/results-reports",
        f"/api/v1/orgs/{other['org']}/brands/{a['brand']}/scheduled-tasks/{task['id']}",
        f"/api/v1/orgs/{other['org']}/brands/{a['brand']}/results-reports/{report_id}",
        f"/api/v1/orgs/{other['org']}/brands/{other['brand']}/scheduled-tasks/{task['id']}",
        f"/api/v1/orgs/{other['org']}/brands/{other['brand']}/scheduled-tasks/{task['id']}/runs",
        f"/api/v1/orgs/{other['org']}/brands/{other['brand']}/results-reports/{report_id}",
    ):
        r = await client.get(b_path, headers=auth(other["owner"]))
        assert r.status_code == 404, (b_path, r.text)
    for verb in ("pause", "resume", "run"):
        r = await client.post(
            f"{base(other)}/scheduled-tasks/{task['id']}/{verb}",
            json={"reason": "x"} if verb == "pause" else None,
            headers=auth(other["owner"]),
        )
        assert r.status_code == 404, (verb, r.text)
    r = await client.delete(
        f"{base(other)}/scheduled-tasks/{task['id']}", headers=auth(other["owner"])
    )
    assert r.status_code == 404
    for org_brand in (base(other), f"/api/v1/orgs/{other['org']}/brands/{a['brand']}"):
        r = await client.patch(
            f"{org_brand}/scheduled-tasks/{task['id']}",
            json={"cadence": "daily", "time_of_day": "06:00"},
            headers=auth(other["owner"]),
        )
        assert r.status_code == 404, (org_brand, r.text)
    # Creating for another organization's brand.
    r = await client.post(
        f"/api/v1/orgs/{other['org']}/brands/{a['brand']}/scheduled-tasks",
        json=WEEKLY_REPORT,
        headers=auth(other["owner"]),
    )
    assert r.status_code == 404, r.text

    # Through the service, in the other organization's session.
    who = await person(client, other, other["owner"])
    them = OrgContext(
        who.org_id,
        "user",
        who.actor_id,
        who.user_id,
        "owner",
        frozenset({"brand.read", "analytics.read", "knowledge.write"}),
    )
    async with tenant_session(them, test_db.app_maker) as s:
        assert await scheduled.list_tasks(s, UUID(a["brand"])) == []
        assert await scheduled.list_reports(s, UUID(a["brand"])) == []
        assert await scheduled.runs_of(s, UUID(task["id"])) == []
        for call in (
            scheduled.get(s, UUID(a["brand"]), UUID(task["id"])),
            scheduled.get_report(s, UUID(a["brand"]), report_id),
            scheduled.execute(s, them, run.id),
            scheduled.pause(s, them, UUID(a["brand"]), UUID(task["id"]), reason="x"),
            scheduled.resume(s, them, UUID(a["brand"]), UUID(task["id"])),
            scheduled.remove(s, them, UUID(a["brand"]), UUID(task["id"])),
            scheduled.run_now(s, them, UUID(a["brand"]), UUID(task["id"])),
            scheduled.update(
                s,
                them,
                UUID(a["brand"]),
                UUID(task["id"]),
                params=None,
                cadence_name="daily",
                time_of_day=datetime(2026, 1, 1, 6).time(),
            ),
        ):
            with pytest.raises(ProblemError, match="not found"):
                await call
        assert await scheduled.fail(s, run.id) is None
    await due_since(test_db, task["id"], 17)
    assert await run_due(test_db, other) == []
    # Organization A's task is still due and runs only in A.
    (again,) = await run_due(test_db, a)
    assert again.organization_id == UUID(a["org"])


async def test_export_and_purge_include_the_new_tables(
    test_db: DbHandles, purge_maker: Maker
) -> None:
    async with test_db.app_maker() as s, s.begin():
        tables = await exports.tenant_tables(s)
    assert {"scheduled_task", "scheduled_task_run", "results_report"} <= set(tables)
    async with purge_maker() as session, session.begin():
        order = [t.name for t in await deletion.purge_plan(session)]
    assert order.index("results_report") < order.index("scheduled_task_run")
    assert order.index("scheduled_task_run") < order.index("scheduled_task")


async def test_a_new_org_s_owner_sets_up_a_task_in_their_brand(client: AsyncClient) -> None:
    """The route answers in the shape the chat assistant and Studio read."""
    owner = new_sub()
    org = await new_org(client, owner)
    brands = (await client.get(f"/api/v1/orgs/{org['id']}/brands", headers=auth(owner))).json()
    b = {"owner": owner, "org": org["id"], "brand": brands[0]["id"]}
    made = await create(client, b, owner, {**TREND_CHECK, "cadence": "monthly", "day_of_month": 28})
    assert made["schedule"] == "on day 28 of every month at 07:30 (Asia/Kolkata)"
    assert (made["weekday"], made["day_of_month"], made["time_of_day"]) == (None, 28, "07:30:00")


async def test_a_report_someone_else_set_up_is_not_a_reader_s_to_stop(
    client: AsyncClient, test_db: DbHandles
) -> None:
    # Regression: the kind's permission is analytics.read, which every role has, so a viewer
    # could pause or remove a report the owner had set up.
    b = await new_brand(client)
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    analyst, _ = await add_member(test_db, UUID(b["org"]), owner_id, "analyst")
    theirs = await create(client, b, b["owner"], WEEKLY_REPORT)
    mine = await create(client, b, viewer, WEEKLY_REPORT)

    def url(task: dict[str, Any], path: str) -> str:
        return f"{base(b)}/scheduled-tasks/{task['id']}/{path}".rstrip("/")

    for method, path, body in (
        ("POST", "pause", {"reason": "not now"}),
        ("POST", "resume", None),
        ("POST", "run", None),
        ("DELETE", "", None),
    ):
        r = await client.request(method, url(theirs, path), json=body, headers=auth(viewer))
        assert (r.status_code, r.json()["code"]) == (403, "not_your_task"), (path, r.text)
        assert r.json()["detail"] == "requires 'reports.write'"
    listed = (await client.get(f"{base(b)}/scheduled-tasks", headers=auth(viewer))).json()
    assert {t["id"]: t["can_manage"] for t in listed} == {theirs["id"]: False, mine["id"]: True}
    seen = (await client.get(url(theirs, ""), headers=auth(viewer))).json()
    assert (seen["status"], seen["removed_at"], seen["can_manage"]) == ("active", None, False)

    # Their own stays theirs to manage.
    paused = await client.post(url(mine, "pause"), json={"reason": "later"}, headers=auth(viewer))
    assert (paused.status_code, paused.json()["status"]) == (200, "paused")
    assert (await client.post(url(mine, "resume"), headers=auth(viewer))).status_code == 200

    # Someone who may edit reports manages anyone's.
    listed = (await client.get(f"{base(b)}/scheduled-tasks", headers=auth(analyst))).json()
    assert {t["can_manage"] for t in listed} == {True}
    by_analyst = await client.post(
        url(mine, "pause"), json={"reason": "duplicate"}, headers=auth(analyst)
    )
    assert (by_analyst.status_code, by_analyst.json()["status"]) == (200, "paused")
    assert (await client.delete(url(theirs, ""), headers=auth(analyst))).status_code == 204


async def test_an_approval_digest_is_its_person_s_own(
    client: AsyncClient, test_db: DbHandles
) -> None:
    # Regression (t2-02): its kind's permission is approvals.decide, so any approver could
    # pause, run or remove the owner's own daily notice.
    b = await new_brand(client)
    owner_id = await user_id_of(client, b["owner"])
    approver, _ = await add_member(test_db, UUID(b["org"]), owner_id, "approver")
    admin, _ = await add_member(test_db, UUID(b["org"]), owner_id, "admin")
    daily = {"kind": "approval_digest", "cadence": "daily", "time_of_day": "09:00"}
    owners = await create(client, b, b["owner"], daily)
    mine = await create(client, b, approver, daily)

    def url(task: dict[str, Any], path: str) -> str:
        return f"{base(b)}/scheduled-tasks/{task['id']}/{path}".rstrip("/")

    for method, path, body in (
        ("POST", "pause", {"reason": "not now"}),
        ("POST", "run", None),
        ("DELETE", "", None),
    ):
        r = await client.request(method, url(owners, path), json=body, headers=auth(approver))
        assert (r.status_code, r.json()["code"]) == (403, "not_your_task"), (path, r.text)
        assert r.json()["title"] == (
            "someone else set this up: only they, or a person who may change the team's "
            "rights, can change it"
        )
    listed = (await client.get(f"{base(b)}/scheduled-tasks", headers=auth(approver))).json()
    assert {t["id"]: t["can_manage"] for t in listed} == {owners["id"]: False, mine["id"]: True}
    # Their own is theirs; an admin managing the team may stop anyone's.
    paused = await client.post(url(mine, "pause"), json={"reason": "away"}, headers=auth(approver))
    assert paused.status_code == 200, paused.text
    by_admin = await client.post(url(owners, "pause"), json={"reason": "left"}, headers=auth(admin))
    assert by_admin.status_code == 200, by_admin.text


def test_the_words_for_rights_cover_every_kind() -> None:
    for kind in scheduled.catalogue():
        assert kind.permission in scheduled_service.RIGHT_WORDS
        assert kind.others is None or kind.others in scheduled_service.OTHERS_WORDS
        assert "." not in scheduled_service.RIGHT_WORDS[kind.permission]


async def test_editing_a_task_that_is_due_keeps_that_run(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Renamed after its time came but before the runner looked: the run still happens."""
    b = await new_brand(client)
    daily = {**WEEKLY_REPORT, "cadence": "daily", "weekday": None}
    task = await create(client, b, b["owner"], daily)
    due = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=2)
    async with test_db.owner_engine.begin() as conn:
        mine = ScheduledTask.id == UUID(task["id"])
        await conn.execute(update(ScheduledTask).where(mine).values(next_run_at=due))
    r = await client.patch(
        f"{base(b)}/scheduled-tasks/{task['id']}",
        json={
            "cadence": "daily",
            "time_of_day": "09:00",
            "params": WEEKLY_REPORT["params"],
            "title": "Renamed",
        },
        headers=auth(b["owner"]),
    )
    assert r.status_code == 200, r.text
    assert datetime.fromisoformat(r.json()["next_run_at"]) == due
    (run,) = await run_due(test_db, b)
    assert run.scheduled_for == due
