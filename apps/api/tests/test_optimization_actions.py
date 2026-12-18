"""Optimization decisions asked of the Action Gateway as the optimization engine (backlog
8.4.1): at L4 a routine budget change (within 20% per campaign per 24 hours and 10% of the
channel's monthly budget per week) or a gate-passing pause runs; a change past the weekly
limit waits for a person; at L1 it is kept as advice; only a proposed, newest, gate-passing
change is ever asked for; decisions stay in their organization."""

from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads import routine
from mos.ads.models import AdDecision
from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest, Approval
from mos.optimization import actions
from mos.optimization.models import OptimizationDecision
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, set_level
from tests.test_ad_budget_changes import learned
from tests.test_ad_campaigns import today
from tests.test_ad_decisions import run
from tests.test_ad_launch import attempt, budget, drafted, launched, person, shown, system
from tests.test_ad_outcomes import sync_until
from tests.test_calendar import Team, problem, team
from tests.test_optimization_scoring import evaluated, weighted

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def level(t: Team, test_db: DbHandles, n: int) -> None:
    ctx = await person(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await set_level(session, ctx, n, department="paid_media")


async def scored(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
    *,
    month_limit: int,
    cpc_floor: str | None = None,
) -> tuple[dict[str, Any], list[OptimizationDecision]]:
    """A running campaign past its learning period with ten days of numbers, a monthly
    budget of its channel, and its decisions: one (a floor) or two (hysteresis)."""
    await weighted(t, cpc_floor=cpc_floor)
    await budget(t, test_db)
    account, c = await drafted(t, test_db)
    first_of_month = today().replace(day=1)
    await budget(
        t,
        test_db,
        name="Meta this month",
        period="month",
        starts_on=first_of_month,
        ends_on=None,
        channel=c["channel"],
        limit_minor=month_limit,
    )
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, store, c) == "active"
    c = await learned(t, test_db, await shown(t, c))
    first = date.fromisoformat(c["first_day"])
    later = first + timedelta(days=9)
    await sync_until(t, test_db, store, account, first, later, monkeypatch)
    out = [await evaluated(t, test_db, c, later)]
    if cpc_floor is None:
        out.append(await evaluated(t, test_db, c, later))
    # The twin's own clock again, so the change runs today.
    monkeypatch.undo()
    return c, out


def asked_path(d: OptimizationDecision) -> str:
    return f"/optimization-decisions/{d.id}/request"


async def stored(test_db: DbHandles, t: Team, d: OptimizationDecision) -> OptimizationDecision:
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(OptimizationDecision, d.id)
        assert row is not None
        session.expunge(row)
        return row


async def request_of(test_db: DbHandles, t: Team, request_id: str) -> ActionRequest:
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(ActionRequest, UUID(request_id))
        assert row is not None
        session.expunge(row)
        return row


async def test_a_routine_budget_change_runs_at_l4_as_the_engine(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # +40,000 a day (20%) over at most 31 days is at most 1,240,000: under 10% of 50,000,000.
    c, (one, two) = await scored(t, test_db, s3_store, monkeypatch, month_limit=50_000_000)
    assert (one.kind, two.kind, two.chosen) == ("hold", "change", "scale_up")
    await level(t, test_db, 4)

    # A hold proposes nothing to ask; an older decision is superseded; a viewer may not.
    assert problem(await t.call("marketer", "POST", asked_path(one))) == (409, "nothing_to_do")
    assert problem(await t.call("viewer", "POST", asked_path(two)))[0] == 403

    r = await t.call("marketer", "POST", asked_path(two))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["gateway_decision"], body["ad_decision_status"]) == ("allow", "requested")
    assert body["decision"]["status"] == "requested"
    asked = await request_of(test_db, t, body["decision"]["action_request_id"])
    assert (asked.requester_type, asked.requester_ref, asked.action_type) == (
        "agent",
        routine.ENGINE,
        "ads.budget_change",
    )
    assert asked.autonomy_level == 4
    assert asked.payload["budget"]["amount_minor"] == 240_000
    async with tenant_session(system(t), test_db.app_maker) as session:
        ad = await session.get(AdDecision, UUID(body["ad_decision_id"]))
        assert ad is not None
        assert (ad.proposed_by_type, ad.proposed_by_ref, ad.requested_by) == (
            "agent",
            routine.ENGINE,
            None,
        )
        assert ad.change["source"] == {
            "kind": "optimization_decision",
            "optimization_decision_id": str(two.id),
            "gate_passed": True,
            "chosen": "scale_up",
        }
        assert ad.expected_outcome["direction"] in ("at_least", "at_most")
        decided = await session.scalar(
            select(AuditEvent.data)
            .where(
                AuditEvent.action == "governance.action.decided",
                AuditEvent.entity_id == asked.id,
            )
            .order_by(AuditEvent.seq)
        )
        assert decided is not None
        assert decided["routine"] is True
        noted = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == two.id)
                .order_by(AuditEvent.seq)
            )
        )
        assert noted == ["optimization.decision.proposed", actions.REQUESTED]

    ran = await run(t, test_db, s3_store, {"id": body["ad_decision_id"]})
    async with tenant_session(system(t), test_db.app_maker) as session:
        ad = await session.get(AdDecision, UUID(body["ad_decision_id"]))
        assert ad is not None
        assert ran == "executed", ad.reason
    assert (await shown(t, c))["budget_minor"] == 240_000
    # Asked once: again is already decided.
    assert problem(await t.call("marketer", "POST", asked_path(two))) == (409, "already_decided")


async def test_past_the_weekly_limit_it_waits_for_a_person_and_at_l1_it_is_advice(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 10% of 5,000,000 is 500,000: +40,000 a day over the month is more.
    _, (_, two) = await scored(t, test_db, s3_store, monkeypatch, month_limit=5_000_000)
    await level(t, test_db, 4)
    r = await t.call("marketer", "POST", asked_path(two))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["gateway_decision"], body["ad_decision_status"]) == ("needs_approval", "requested")
    asked = await request_of(test_db, t, body["decision"]["action_request_id"])
    assert [x["code"] for x in asked.reasons] == ["not_routine"]
    async with tenant_session(system(t), test_db.app_maker) as session:
        waiting = await session.scalar(
            select(Approval).where(Approval.action_request_id == asked.id)
        )
        assert waiting is not None
    assert await run(t, test_db, s3_store, {"id": body["ad_decision_id"]}) == "awaiting_approval"


async def test_at_l1_the_engine_is_kept_as_advice(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, (_, two) = await scored(t, test_db, s3_store, monkeypatch, month_limit=50_000_000)
    r = await t.call("marketer", "POST", asked_path(two))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["gateway_decision"], body["ad_decision_status"]) == ("deny", "rejected")
    assert (await stored(test_db, t, two)).status == "rejected"
    assert (await shown(t, c))["budget_minor"] == 200_000


async def test_a_gate_passing_pause_is_routine_at_l4(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, [d] = await scored(
        t, test_db, s3_store, monkeypatch, month_limit=50_000_000, cpc_floor="0.02"
    )
    assert (d.kind, d.chosen) == ("change", "pause")
    await level(t, test_db, 4)
    r = await t.call("marketer", "POST", asked_path(d))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["gateway_decision"] == "allow"
    asked = await request_of(test_db, t, body["decision"]["action_request_id"])
    assert (asked.action_type, asked.requester_ref) == ("ads.pause", routine.ENGINE)
    assert await run(t, test_db, s3_store, {"id": body["ad_decision_id"]}) == "executed"
    assert (await shown(t, c))["status"] == "paused"


async def test_only_a_gate_passing_change_is_asked_and_it_stays_in_its_organization(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    await weighted(t)
    _, c = await drafted(t, test_db)
    r = await t.call("marketer", "POST", f"/ad-campaigns/{c['id']}/optimization-decisions")
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["kind"] == "insufficient_data"
    path = f"/optimization-decisions/{d['id']}/request"
    assert problem(await t.call("marketer", "POST", path)) == (409, "nothing_to_do")

    other = await team(client, test_db)
    h = auth(other.subs["owner"])
    for base in (other.base, t.base):
        got = await client.post(f"{base}{path}", headers=h)
        assert got.status_code in (403, 404)
