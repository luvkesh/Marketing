"""Observed outcomes of optimization decisions (backlog 8.2.3): when the ad decision the
optimization engine asked for is judged (``mos.ads.outcomes``), its outcome is copied onto
the optimization decision, which becomes ``evaluated``; missing numbers are unavailable
with met unknown, never a miss; two verified misses in a row of the engine's autonomous
changes lower that action one level; decisions stay in their organization."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import outcomes as ad_outcomes
from mos.ads import routine
from mos.ads.models import AdCampaign, AdDecision
from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance import demotion
from mos.governance import service as governance
from mos.governance.models import ActionRequest
from mos.optimization import outcomes
from mos.optimization.models import OptimizationDecision
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, set_level
from tests.test_ad_decisions import run
from tests.test_ad_launch import drafted, person, system
from tests.test_ad_outcomes import judged, sync_until
from tests.test_calendar import Team, team
from tests.test_optimization_actions import asked_path, level, scored, stored

pytestmark = pytest.mark.integration

PLACE = demotion.Place("paid_media", "meta", "ads.budget_change")


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def follow(test_db: DbHandles, t: Team) -> int:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await outcomes.follow(session, system(t))


async def test_the_engines_change_is_evaluated_from_its_ad_decisions_outcome(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, (_, two) = await scored(t, test_db, s3_store, monkeypatch, month_limit=50_000_000)
    await level(t, test_db, 4)
    r = await t.call("marketer", "POST", asked_path(two))
    assert r.status_code == 200, r.text
    ad_id = r.json()["ad_decision_id"]
    assert await run(t, test_db, s3_store, {"id": ad_id}) == "executed"
    # Not judged yet: nothing to copy, still requested.
    assert await follow(test_db, t) == 0
    assert (await stored(test_db, t, two)).status == "requested"

    async with tenant_session(system(t), test_db.app_maker) as session:
        ad = await session.get(AdDecision, UUID(ad_id))
        assert ad is not None
        assert ad.evaluate_after is not None
        evaluate_after = ad.evaluate_after
        campaign = await session.get(AdCampaign, ad.ad_campaign_id)
        assert campaign is not None
        account = {"id": str(campaign.integration_account_id)}
    settled = evaluate_after + timedelta(days=4)
    await sync_until(
        t, test_db, s3_store, account, date.fromisoformat(c["first_day"]), settled, monkeypatch
    )
    assert (await judged(t, test_db, account, settled)).evaluated == 1
    assert await follow(test_db, t) == 1

    found = await stored(test_db, t, two)
    assert found.status == "evaluated"
    o = found.observed_outcome
    assert o is not None
    async with tenant_session(system(t), test_db.app_maker) as session:
        ad = await session.get(AdDecision, UUID(ad_id))
        assert ad is not None
        assert ad.observed_outcome is not None
        for key in outcomes.COPIED:
            assert o[key] == ad.observed_outcome[key], key
        assert (o["ad_decision_id"], o["expected"], o["source"]) == (
            ad_id,
            ad.expected_outcome,
            "ad_decision",
        )
        [event] = await session.scalars(
            select(OutboxEvent.data).where(
                OutboxEvent.entity_id == two.id, OutboxEvent.event_type == outcomes.EVALUATED
            )
        )
        assert event["classification"] == o["classification"]
        noted = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == two.id)
                .order_by(AuditEvent.seq)
            )
        )
        assert noted[-1] == outcomes.EVALUATED
    # The keys learnings reads of a decision outcome are all there.
    assert {"kpi_key", "kpi_version", "met", "classification", "after", "data_realm"} <= set(o)
    # Followed once.
    assert await follow(test_db, t) == 0


# --- rows made directly, for the edges ----------------------------------------------------


async def _engine_decision(
    session: AsyncSession,
    t: Team,
    campaign_id: UUID,
    n: int,
    observed: dict[str, Any] | None,
) -> tuple[OptimizationDecision, AdDecision]:
    """An optimization decision the engine asked for at L5 (allowed, autonomous) and its ad
    decision, ``evaluated`` with ``observed`` (or still executed when None)."""
    org, brand = UUID(t.org), UUID(t.brand)
    req = ActionRequest(
        organization_id=org,
        brand_id=brand,
        requester_type="agent",
        requester_ref=routine.ENGINE,
        department="paid_media",
        channel="meta",
        action_type="ads.budget_change",
        target_ref={},
        payload={},
        payload_hash="0" * 64,
        idempotency_key=f"budget-{uuid7()}",
        decision="allow",
        reasons=[],
        autonomy_level=5,
        policy_version="none",
    )
    session.add(req)
    await session.flush()
    opt = OptimizationDecision(
        organization_id=org,
        brand_id=brand,
        ad_campaign_id=campaign_id,
        kind="change",
        status="requested",
        candidates=[],
        chosen="scale_up",
        rationale="Scale up: the cost per click is well below the floor.",
        data_refs=[f"ad_campaign:{campaign_id}"],
        gate={"passed": True},
        method_versions={},
        inputs={},
        expected_outcome={"kpis": [], "within_days": 3},
        action_request_id=req.id,
        data_realm="demo",
        evaluated_at=datetime.now(UTC),
    )
    session.add(opt)
    ad = AdDecision(
        organization_id=org,
        brand_id=brand,
        ad_campaign_id=campaign_id,
        kind="budget_change",
        change={"source": {"kind": "optimization_decision"}},
        rationale="Optimization decision: scale up the budget.",
        data_refs=[f"ad_campaign:{campaign_id}"],
        expected_outcome={
            "kpi_key": "cpc",
            "direction": "at_most",
            "target": "1",
            "within_days": 3,
        },
        observed_outcome=observed,
        status="executed" if observed is None else "evaluated",
        action_request_id=req.id,
        proposed_by_type="agent",
        proposed_by_ref=routine.ENGINE,
        evaluate_after=date(2026, 12, 1) + timedelta(days=n),
        executed_at=datetime.now(UTC),
    )
    session.add(ad)
    await session.flush()
    return opt, ad


def _outcome(met: bool | None, classification: str = "calculated") -> dict[str, Any]:
    return {
        "kpi_key": "cpc",
        "kpi_version": 1,
        "direction": "at_most",
        "after": {"status": "ok", "value": "2.5", "days_reported": 3, "observation_ids": []},
        "before": None,
        "change_percent": None,
        "met": met,
        "classification": classification,
        "reason": None,
        "data_realm": "demo",
        "evaluated_on": "2026-12-10",
    }


async def _campaign(t: Team, test_db: DbHandles) -> UUID:
    _, c = await drafted(t, test_db)
    return UUID(c["id"])


async def test_missing_numbers_are_unavailable_never_a_miss(t: Team, test_db: DbHandles) -> None:
    campaign = await _campaign(t, test_db)
    async with tenant_session(system(t), test_db.app_maker) as session:
        waiting, _ = await _engine_decision(session, t, campaign, 1, None)
        gone, _ = await _engine_decision(
            session, t, campaign, 2, _outcome(None, "unavailable") | {"reason": "zero clicks"}
        )
        # An outcome that claims a miss over an unavailable value is still unavailable.
        odd, _ = await _engine_decision(session, t, campaign, 3, _outcome(False, "unavailable"))
        ids = waiting.id, gone.id, odd.id
    assert await follow(test_db, t) == 2
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = {i: await session.get(OptimizationDecision, i) for i in ids}
    still = rows[ids[0]]
    assert still is not None
    assert (still.status, still.observed_outcome) == ("requested", None)
    for i, why in ((ids[1], "zero clicks"), (ids[2], "the ad decision's outcome has no value")):
        row = rows[i]
        assert row is not None
        assert row.observed_outcome is not None
        assert row.status == "evaluated"
        o = row.observed_outcome
        assert (o["met"], o["classification"], o["change_percent"], o["reason"]) == (
            None,
            "unavailable",
            None,
            why,
        )
    assert (
        outcomes.observed_of(
            AdDecision(id=uuid7(), observed_outcome={"met": "no"}, expected_outcome={})
        )["met"]
        is None
    )


async def test_two_misses_in_a_row_by_the_engine_demote_and_the_decisions_are_evaluated(
    t: Team, test_db: DbHandles
) -> None:
    campaign = await _campaign(t, test_db)
    ctx = system(t)
    owner = await person(t)
    async with tenant_session(owner, test_db.app_maker) as session:
        await set_level(session, owner, 5, department="paid_media")

    async def judged_one(n: int, met: bool | None) -> UUID:
        async with tenant_session(ctx, test_db.app_maker) as session:
            opt, ad = await _engine_decision(
                session,
                t,
                campaign,
                n,
                _outcome(met, "calculated" if met is not None else "unavailable"),
            )
            await ad_outcomes._second_miss(session, ctx, ad)
            await outcomes.follow(session, ctx)
            return opt.id

    async def level_now() -> int:
        async with tenant_session(ctx, test_db.app_maker) as session:
            return await governance.resolve_autonomy(
                session, UUID(t.brand), PLACE.department, PLACE.channel, PLACE.action_type
            )

    first = await judged_one(1, False)
    assert await level_now() == 5
    await judged_one(2, None)  # unavailable: neither a miss nor a break in the run
    assert await level_now() == 5
    second = await judged_one(3, False)
    assert await level_now() == 4
    async with tenant_session(ctx, test_db.app_maker) as session:
        for i in (first, second):
            row = await session.get(OptimizationDecision, i)
            assert row is not None
            assert row.observed_outcome is not None
            assert (row.status, row.observed_outcome["met"]) == ("evaluated", False)


async def test_another_organization_never_follows_or_sees_them(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    campaign = await _campaign(t, test_db)
    async with tenant_session(system(t), test_db.app_maker) as session:
        opt, _ = await _engine_decision(session, t, campaign, 1, _outcome(False))
    other = await team(client, test_db)
    assert await follow(test_db, other) == 0
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert await session.get(OptimizationDecision, opt.id) is None
    assert (await stored(test_db, t, opt)).status == "requested"
    assert await follow(test_db, t) == 1
    path = f"/optimization-decisions/{opt.id}"
    mine = await stored(test_db, t, opt)
    assert mine.status == "evaluated"
    assert mine.observed_outcome is not None
    assert mine.observed_outcome["met"] is False
    for base in (other.base, t.base):
        got = await client.get(f"{base}{path}", headers=auth(other.subs["owner"]))
        assert got.status_code in (403, 404)
