"""The Daily Grow by email: a person's own morning email of the brand's page, asked of the
gateway as ``email.daily_grow`` by their schedule and sent once by the platform's sender.
Every number is the page's own: unavailable is said with its reason, never a zero."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.audit.models import AuditEvent
from mos.connectors import notices
from mos.core.config import get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance import service as governance
from mos.governance.models import ActionExecution, ActionRequest
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for
from mos.notices import daily_grow, sending
from mos.notices.models import DailyGrowNotice
from mos.outbox.models import OutboxEvent
from mos.scheduled_tasks import kinds as task_kinds
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org
from tests.test_approval_digest import TOKENS, WEB_URL, system
from tests.test_scheduled_tasks import due_since, run_due

ORG, BRAND = UUID(int=1), UUID(int=2)


def mv(value: str | None, unit: str = "count", currency: str | None = None, **more: Any) -> Any:
    return {
        "status": "ok" if value is not None else "unavailable",
        "value": value,
        "unit": unit,
        "currency": currency,
        **more,
    }


def page(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "today": date(2026, 12, 28),
        "day": date(2026, 12, 27),
        "method": "daily@1",
        "numbers": [
            {
                "kind": "kpi",
                "label": "Impressions",
                "yesterday": mv("1200"),
                "change": mv("12.4", "percent"),
            },
            {
                "kind": "spend",
                "label": "Ad spend (INR)",
                "yesterday": mv(None, reason="no spend was reported for this day"),
                "change": mv(None, "percent"),
            },
            {
                "kind": "orders",
                "label": "Orders (INR)",
                "yesterday": mv("3"),
                "value_yesterday": mv("250000.5", "currency", "INR"),
                "change": mv("-40", "percent"),
            },
        ],
        "sales_by_channel": {
            "status": "ok",
            "by_channel": [
                {"channel": "instagram", "orders": 1, "sales": mv("1000", "currency", "INR")}
            ],
        },
        "post_sales": {"posts": [], "posts_with_links": 0},
        "posts": [{"channel": "instagram", "impressions": mv(None)}],
        "waiting": [
            {"label": "Approvals waiting", "now": mv("2")},
            {"label": "New ideas to look at", "now": mv("0")},
        ],
        "actions": [{"title": "Approve what waits", "why": "Two posts wait for your yes."}],
        **changes,
    }
    return values


def test_the_email_says_each_number_as_the_page_does() -> None:
    subject, text = daily_grow.compose(
        page(), "Main", web_url=WEB_URL, org_id=ORG, brand_id=BRAND, business="Aertrip"
    )
    assert subject == "The Daily Grow for Aertrip · Main, Monday 28 December"
    lines = text.splitlines()
    assert lines[0] == "The Daily Grow: Aertrip · Main"
    assert lines[1] == "Monday 28 December 2026. Your business on one page, every morning."
    assert "Yesterday, Sunday 27 December 2026" in lines
    assert "- Impressions: 1,200, up 12% on the day before" in lines
    # Missing is said with its reason, never a zero, and has no change.
    assert "- Ad spend (INR): not known yet (no spend was reported for this day)" in lines
    assert "- Orders (INR): 3, worth ₹2,50,000.50, down 40% on the day before" in lines
    assert "- Instagram: ₹1,000.00 from 1 order" in lines
    assert "- Instagram: views not sent by the platform yet" in lines
    # Only what waits is listed; a zero count is left out.
    assert "- Approvals waiting: 2" in lines
    assert not any("New ideas" in line for line in lines)
    assert "1. Approve what waits. Two posts wait for your yes." in lines
    assert f"The whole page: {WEB_URL}/o/{ORG}/b/{BRAND}/daily" in lines
    # No post had its own link: the section is left out rather than guessed.
    assert "What posts brought in" not in lines


def test_sales_that_cannot_be_placed_say_why() -> None:
    quiet = page(
        sales_by_channel={"status": "unavailable", "reason": "no order had a visit before it"},
        posts=[],
        waiting=[],
        actions=[],
        post_sales={
            "posts": [
                {"topic": "Goa in monsoon", "orders": 2, "sales": mv("900", "currency", "INR")},
                {"topic": "Nothing yet", "orders": 0, "sales": mv(None, "currency", "INR")},
            ]
        },
    )
    _, text = daily_grow.compose(quiet, "Main", web_url=WEB_URL, org_id=ORG, brand_id=BRAND)
    lines = text.splitlines()
    assert "- Not known yet (no order had a visit before it)" in lines
    assert "- Goa in monsoon: ₹900.00 from 2 orders" in lines
    assert not any("Nothing yet" in line for line in lines)
    for gone in ("Posted yesterday", "Waiting on you", "Do today"):
        assert gone not in lines


def test_numbers_read_as_people_read_them() -> None:
    assert daily_grow.number(mv("0")) == "0"
    assert daily_grow.channel("google_ads") == "Google Ads"
    assert daily_grow.channel("direct_visit") == "Direct visit"
    assert daily_grow.number(mv("1234.567", "percent")) == "1234.6%"
    assert daily_grow.number(mv("3.1", "ratio")) == "3.10 times"
    assert daily_grow.number(mv("1", "days")) == "1 day"
    assert daily_grow.number(mv(None)) == "not known yet"
    assert daily_grow.change({"change": mv("0.3", "percent")}) == "the same as the day before"
    assert daily_grow.change({"change": mv(None, "percent")}) is None


# --- through the gateway -------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def owner_org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = UUID(await first_brand(client, owner, created["id"]))
    return Org(owner, UUID(created["id"]), brand, await user_id_of(client, owner))


NOW = datetime(2026, 12, 28, 2, 30, tzinfo=UTC)


@pytest.mark.integration
async def test_the_morning_email_goes_out_once_through_the_gateway(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    org = await owner_org(client)
    ctx = org.ctx()
    box = notices.RecordedNotices()
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await daily_grow.queue(session, ctx, org.brand_id, web_url=WEB_URL, now=NOW)
        notice_id = row.id
        assert row.status == "queued"
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None
        assert (asked.action_type, asked.decision, asked.requester_type) == (
            notices.DAILY_ACTION,
            "allow",
            "user",
        )
        assert asked.payload["user_id"] == str(org.owner_id)
        # Who it is for is an id, never an address.
        assert "@" not in asked.payload["subject"] + asked.payload["text"]
        # A new business has no numbers yet: the email says so, it shows no zeros.
        assert "not known yet" in asked.payload["text"]
        events = await session.scalars(
            select(OutboxEvent.event_type).where(OutboxEvent.entity_id == notice_id)
        )
        assert events.all() == ["notices.daily_grow.queued"]
        with pytest.raises(ProblemError) as again:
            await daily_grow.queue(session, ctx, org.brand_id, web_url=WEB_URL, now=NOW)
        assert again.value.code == "already_made"

    async with tenant_session(system(org), test_db.app_maker) as session:
        done = await sending.send_daily(session, system(org), s3_store, TOKENS, box, notice_id)
    assert done.status == "sent"
    [sent] = box.sent
    assert sent.subject.startswith("The Daily Grow for ")
    async with tenant_session(system(org), test_db.app_maker) as session:
        repeat = await sending.send_daily(session, system(org), s3_store, TOKENS, box, notice_id)
        assert repeat.status == "sent"
        executions = (
            await session.scalars(
                select(ActionExecution).where(ActionExecution.action_request_id == asked.id)
            )
        ).all()
        audit = (
            await session.scalars(
                select(AuditEvent).where(AuditEvent.entity_id == notice_id).order_by(AuditEvent.seq)
            )
        ).all()
    assert len(box.sent) == 1
    assert [(e.status, e.verified) for e in executions] == [("succeeded", True)]
    assert [e.action for e in audit] == ["notices.daily_grow.queued", "notices.daily_grow.sent"]
    assert sent.to not in str([e.data for e in audit])


@pytest.mark.integration
async def test_a_pause_a_lost_right_or_no_sender_sends_nothing(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    org = await owner_org(client)
    ctx = org.ctx()
    box = notices.RecordedNotices()
    async with tenant_session(ctx, test_db.app_maker) as session:
        paused, _ = await governance.pause(
            session, ctx, scope_type="org", brand_id=None, scope_key=None, reason="Stop"
        )
    with pytest.raises(ProblemError) as held:
        async with tenant_session(ctx, test_db.app_maker) as session:
            await daily_grow.queue(session, ctx, org.brand_id, web_url=WEB_URL, now=NOW)
    assert held.value.code == "action_not_allowed"
    async with tenant_session(ctx, test_db.app_maker) as session:
        await governance.release(session, ctx, paused.id, "Go")
        first = (await daily_grow.queue(session, ctx, org.brand_id, web_url=WEB_URL, now=NOW)).id
    async with tenant_session(system(org), test_db.app_maker) as session:
        unsent = await sending.send_daily(session, system(org), s3_store, TOKENS, None, first)
    assert (unsent.status, unsent.reason) == (
        "failed",
        "No notice sender is set up in this deployment.",
    )

    # A member who may not read results gets none; one who loses the right before the send
    # is skipped.
    viewer_sub, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    viewer_id = await user_id_of(client, viewer_sub)
    no_results = OrgContext(
        org_id=org.org_id,
        actor_type="user",
        actor_id=viewer_id,
        user_id=viewer_id,
        role="viewer",
        permissions=permissions_for("viewer") - {daily_grow.PERMISSION},
    )
    async with tenant_session(no_results, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as refused:
            await daily_grow.queue(session, no_results, org.brand_id, web_url=WEB_URL, now=NOW)
        assert refused.value.status == 403
    marketer_sub, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer")
    marketer_id = await user_id_of(client, marketer_sub)
    marketer = OrgContext(
        org_id=org.org_id,
        actor_type="user",
        actor_id=marketer_id,
        user_id=marketer_id,
        role="marketer",
        permissions=permissions_for("marketer"),
    )
    async with tenant_session(marketer, test_db.app_maker) as session:
        theirs = (
            await daily_grow.queue(session, marketer, org.brand_id, web_url=WEB_URL, now=NOW)
        ).id
        member = await session.scalar(
            select(DailyGrowNotice.user_id).where(DailyGrowNotice.id == theirs)
        )
        assert member == marketer_id
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            update(Membership)
            .where(Membership.organization_id == org.org_id, Membership.user_id == marketer_id)
            .values(status="revoked")
        )
    async with tenant_session(system(org), test_db.app_maker) as session:
        gone = await sending.send_daily(session, system(org), s3_store, TOKENS, box, theirs)
    assert gone.status == "skipped"
    assert box.sent == []


# --- the schedule a person turns on --------------------------------------------------

MORNING = {"kind": "daily_grow", "cadence": "daily", "time_of_day": "08:00"}


@pytest.mark.integration
async def test_a_person_turns_on_their_own_morning_email(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await owner_org(client)
    b = {"org": str(org.org_id), "brand": str(org.brand_id), "owner": org.owner}
    url = f"{org.base}/brands/{org.brand_id}"
    made = await client.post(f"{url}/scheduled-tasks", json=MORNING, headers=auth(org.owner))
    assert made.status_code == 201, made.text
    task = made.json()
    assert (task["kind"], task["title"]) == ("daily_grow", "The Daily Grow by email")
    again = await client.post(f"{url}/scheduled-tasks", json=MORNING, headers=auth(org.owner))
    assert (again.status_code, again.json()["code"]) == (409, "already_on")

    await due_since(test_db, task["id"], 1)
    [first] = await run_due(test_db, b)
    assert (first.status, first.result_ref_type) == ("succeeded", "daily_grow_notice")
    later = await due_since(test_db, task["id"], 0)
    [second] = await run_due(test_db, b, now=later + timedelta(minutes=1))
    # The same morning again (the brand's day has not turned): nothing more is made.
    assert (second.status, second.reason_code) == ("skipped", "already_made")
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = (await session.scalars(select(DailyGrowNotice.day))).all()
        assert len(rows) == len(set(rows))

    # A deployment that cannot send email offers no morning email.
    hosted = get_settings().model_copy(update={"environment": "production"})
    monkeypatch.setattr(task_kinds, "get_settings", lambda: hosted)
    kinds_now = (await client.get(f"{url}/scheduled-task-kinds", headers=auth(org.owner))).json()
    found = next(k for k in kinds_now if k["key"] == "daily_grow")
    assert found["available"] is False
