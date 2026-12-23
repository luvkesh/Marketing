"""A paid campaign's life around its ad account and its days (round-two fixes): an ad
account is not disconnected while a campaign on it may spend; a running campaign past its
last day reads ended and takes no decision, and is marked so after the account's next read;
the platform's settling-in never outlasts the campaign; a refused launch keeps its reason;
a campaign that could cost more than any budget holds is refused at draft time; a decided
approval wakes the launch or decision waiting on it; and a practice ad account spends in
the business's own currency."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from mos.ads import campaigns, launch
from mos.ads.models import AdCampaign
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.orchestration.relay import waiting_on_approval
from mos.orchestration.types import (
    AD_CAMPAIGN_CHANGED,
    AD_DECISION_CHANGED,
    AdCampaignRequest,
    AdDecisionRequest,
)
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_campaigns import ZONE, body, draft, many, today
from tests.test_ad_decisions import decide, running
from tests.test_ad_decisions import run as run_decision
from tests.test_ad_launch import (
    attempt,
    audit_kinds,
    budget,
    drafted,
    launched,
    requests_of,
    shown,
    system,
)
from tests.test_calendar import Team, problem, team
from tests.test_publications import approved_adaptation, connect

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def revoke(t: Team, account: dict[str, Any]) -> Any:
    return await t.call("owner", "POST", f"/integrations/{account['id']}/revoke", {})


async def set_days(test_db: DbHandles, t: Team, c: dict[str, Any], first: date, last: date) -> None:
    """Time passing: the campaign's days are moved into the past."""
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(AdCampaign, UUID(c["id"]))
        assert row is not None
        row.first_day, row.last_day = first, last


async def test_an_ad_account_is_not_disconnected_while_a_campaign_on_it_may_spend(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    r = await revoke(t, account)
    assert problem(r) == (409, "campaigns_running"), r.text
    assert c["name"] in r.json()["title"]
    assert r.json()["detail"]["campaigns"] == [
        {"id": c["id"], "name": c["name"], "status": "active"}
    ]
    [kept] = [a for a in await many(t, "/integrations") if a["id"] == account["id"]]
    assert kept["status"] == "connected"
    # Paused, it spends nothing: the account may go, and the campaign says it is gone.
    paused = (await decide(t, c)).json()
    assert await run_decision(t, test_db, s3_store, paused) == "executed"
    r = await revoke(t, account)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "revoked"


async def test_a_draft_does_not_hold_its_ad_account(t: Team, test_db: DbHandles) -> None:
    account, _ = await drafted(t, test_db)
    r = await revoke(t, account)
    assert r.status_code == 200, r.text


async def test_a_running_campaign_past_its_last_day_has_ended(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    yesterday = today() - timedelta(days=1)
    await set_days(test_db, t, c, yesterday - timedelta(days=5), yesterday)
    out = await shown(t, c)
    assert out["status"] == "ended"
    listed = await many(t, "/ad-campaigns?status=ended")
    assert [x["id"] for x in listed] == [c["id"]]
    assert await many(t, "/ad-campaigns?status=active") == []
    # No decision changes it, a pause included.
    assert problem(await decide(t, out)) == (409, "campaign_ended")
    # It no longer holds its ad account.
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        await campaigns.keeps_account(session, row)
    # The account's next read marks it ended, once, with an audit event.
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await launch.end_past(session, system(t), UUID(account["id"])) == 1
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await launch.end_past(session, system(t), UUID(account["id"])) == 0
    after = await shown(t, c)
    assert after["status"] == "ended"
    assert after["reason"] == f"Ended after its last day, {campaigns.day_label(yesterday)}."
    assert (await audit_kinds(test_db, t, c["id"]))[-1] == "ads.campaign.ended"


async def test_an_ended_campaign_says_it_ended_not_why_it_was_paused(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store)
    paused = (await decide(t, c)).json()
    assert await run_decision(t, test_db, s3_store, paused) == "executed"
    assert (await shown(t, c))["status"] == "paused"
    yesterday = today() - timedelta(days=1)
    await set_days(test_db, t, c, yesterday - timedelta(days=5), yesterday)
    # Not yet marked ended by a read: it still reads ended, with its last day.
    out = await shown(t, c)
    assert out["status"] == "ended"
    assert out["reason"] == f"Ended after its last day, {campaigns.day_label(yesterday)}."
    # Why it was paused stays in its history.
    decisions = await many(t, f"/ad-campaigns/{c['id']}/decisions")
    assert [d["kind"] for d in decisions] == ["launch", "pause"]


async def test_a_campaign_still_in_its_days_is_not_ended(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await launch.end_past(session, system(t), UUID(account["id"])) == 0
    assert (await shown(t, c))["status"] == "active"


async def test_settling_in_never_outlasts_a_short_campaign(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    first = today() + timedelta(days=1)
    last = first + timedelta(days=2)
    _, c = await drafted(t, test_db, first_day=first.isoformat(), last_day=last.isoformat())
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    out = await shown(t, c)
    ends = datetime.combine(last + timedelta(days=1), time(0), ZoneInfo(ZONE))
    assert datetime.fromisoformat(out["learning_until"]) == ends


async def test_a_refused_launch_keeps_why_on_its_decision(t: Team, test_db: DbHandles) -> None:
    _, c = await drafted(t, test_db)  # no budget in INR: the gateway refuses
    back = (await launched(t, c)).json()
    decisions = await many(t, f"/ad-campaigns/{c['id']}/decisions")
    assert decisions[0]["status"] == "rejected"
    assert decisions[0]["reason"] == back["reason"]
    assert decisions[0]["reason"].startswith("Your controls stopped it")


async def test_a_campaign_that_could_cost_more_than_any_budget_holds_is_refused(
    t: Team, test_db: DbHandles
) -> None:
    account = await connect(t, "simulated_meta_ads", f"ads-{uuid7()}")
    adaptation = await approved_adaptation(t, test_db)
    first = today() + timedelta(days=1)
    # Within the per-day limit, but Meta may spend 25% past a daily budget on 366 days.
    huge = body(
        account,
        adaptation,
        budget_minor=10**13,
        first_day=first.isoformat(),
        last_day=(first + timedelta(days=365)).isoformat(),
    )
    r = await draft(t, huge)
    assert problem(r) == (422, "budget_too_large"), r.text
    assert "more than any budget can hold" in r.json()["title"]


async def test_a_currency_mismatch_names_the_account_s_currency(
    t: Team, test_db: DbHandles
) -> None:
    account = await connect(t, "simulated_meta_ads", f"ads-{uuid7()}")
    adaptation = await approved_adaptation(t, test_db)
    r = await draft(t, body(account, adaptation, currency="USD"))
    assert problem(r) == (422, "currency_mismatch")
    assert r.json()["detail"] == {"currency": "INR"}


async def test_a_launch_names_its_run_so_an_approval_wakes_it(t: Team, test_db: DbHandles) -> None:
    await budget(t, test_db)
    _, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    [request] = await requests_of(test_db, t, c)
    assert request.target_ref["launch"] == 1
    async with tenant_session(system(t), test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(OutboxEvent.data).where(
                    OutboxEvent.entity_id == UUID(c["id"]),
                    OutboxEvent.event_type == launch.REQUESTED,
                )
            )
        )
    assert [e["launch"] for e in events] == [request.target_ref["launch"]]


def _decided(data: dict[str, Any]) -> OutboxEvent:
    return OutboxEvent(
        organization_id=uuid4(),
        entity_id=uuid4(),
        event_type="governance.approval.decided",
        entity_type="approval",
        data=data,
    )


def test_a_decided_approval_wakes_the_paid_campaign_run_waiting_on_it() -> None:
    campaign, decision = uuid4(), uuid4()
    launch_event = _decided(
        {
            "status": "approved",
            "action_type": "ads.create_campaign",
            "target_ref": {"ad_campaign_id": str(campaign), "launch": 2},
        }
    )
    expected = AdCampaignRequest(
        org_id=launch_event.organization_id, campaign_id=campaign, launch=2
    ).workflow_id
    assert waiting_on_approval(launch_event) == (expected, AD_CAMPAIGN_CHANGED)
    decision_event = _decided(
        {
            "status": "approved",
            "action_type": "ads.budget_change",
            "target_ref": {"ad_campaign_id": str(campaign), "ad_decision_id": str(decision)},
        }
    )
    wanted = AdDecisionRequest(
        org_id=decision_event.organization_id, decision_id=decision
    ).workflow_id
    assert waiting_on_approval(decision_event) == (wanted, AD_DECISION_CHANGED)
    # A launch asked before runs were named, or anything else, waits for its next look.
    for data in (
        {"action_type": "ads.create_campaign", "target_ref": {"ad_campaign_id": str(campaign)}},
        {"action_type": "content.publish", "target_ref": {"publication_id": str(campaign)}},
        {"action_type": "ads.create_campaign", "target_ref": {"ad_campaign_id": "x", "launch": 1}},
        {},
    ):
        assert waiting_on_approval(_decided(data)) is None


async def test_a_practice_ad_account_spends_in_the_business_s_currency(
    client: AsyncClient, test_db: DbHandles
) -> None:
    usd = await team(client, test_db)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET default_currency = 'USD' WHERE id = :id"),
            {"id": UUID(usd.org)},
        )
    account = await connect(usd, "simulated_meta_ads", f"ads-{uuid7()}")
    async with tenant_session(system(usd), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(usd.brand), UUID(account["id"]))
        read = await campaigns._read_account(session, system(usd), row)
    assert read.currency == "USD"


def test_a_running_campaign_is_over_only_after_its_last_day_in_the_account_s_zone() -> None:
    c = AdCampaign(status="active", time_zone=ZONE, last_day=date(2026, 12, 27))
    # 27 Dec 23:30 in Kolkata is 18:00 UTC: still its last day.
    assert not campaigns.over(c, datetime(2026, 12, 27, 18, 0, tzinfo=UTC))
    assert campaigns.status_of(c, datetime(2026, 12, 27, 18, 0, tzinfo=UTC)) == "active"
    # 28 Dec 00:30 in Kolkata.
    assert campaigns.over(c, datetime(2026, 12, 27, 19, 0, tzinfo=UTC))
    assert campaigns.status_of(c, datetime(2026, 12, 27, 19, 0, tzinfo=UTC)) == "ended"
    c.status = "draft"
    assert not campaigns.over(c, datetime(2027, 1, 5, tzinfo=UTC))
