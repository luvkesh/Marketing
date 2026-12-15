"""Pausing and resuming a running paid campaign as decisions (backlog 7.4.3, part 1): each
states why, what it rests on and what it expects; the Action Gateway decides as the person;
the connector worker changes the platform's campaign and reads it back; a lost answer is
asked again without changing anything twice; a pause refuses a resume, never a pause."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads import decisions
from mos.audit.models import AuditEvent
from mos.connectors.sdk import ApprovedAction, ExecutionResult, TransientError
from mos.connectors.simulated.ads import _SimulatedAds
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations import service as integrations
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_campaigns import ZONE
from tests.test_ad_launch import attempt, budget, drafted, launched, shown, system, twin
from tests.test_calendar import Team, problem, team
from tests.test_publish_engine import TOKENS

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def why(kind: str = "pause", **fields: Any) -> dict[str, Any]:
    return {
        "kind": kind,
        "rationale": "CPC doubled in three days while clicks fell by half.",
        "data_refs": ["kpi:cpc"],
        "expected_outcome": {
            "kpi_key": "cpc",
            "direction": "decrease",
            "change_percent": 20,
            "within_days": 7,
        },
        **fields,
    }


async def running(
    t: Team, test_db: DbHandles, store: S3ObjectStore, ref: str | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    account, c = await drafted(t, test_db, ref=ref)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, store, c) == "active"
    return account, await shown(t, c)


async def decide(t: Team, c: dict[str, Any], who: str = "marketer", **body: Any) -> Any:
    return await t.call(
        who, "POST", f"/ad-campaigns/{c['id']}/decisions", why(**body) | {"version": c["version"]}
    )


async def run(t: Team, test_db: DbHandles, store: S3ObjectStore, d: dict[str, Any]) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        done = await decisions.attempt(session, system(t), store, TOKENS, UUID(d["id"]))
    return done.status


async def status_on_platform(test_db: DbHandles, t: Team, account: dict[str, Any], ref: str) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        acct = integrations.account_for(row)
    [found] = [x for x in await twin().campaigns(acct) if x.ref == ref]
    return found.status


async def test_a_campaign_is_paused_and_resumed_by_decisions_read_back(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    for who in ("viewer", "approver"):
        assert problem(await decide(t, c, who)) == (403, "forbidden")
    r = await decide(t, c)
    assert r.status_code == 201, r.text
    paused = r.json()
    assert (paused["kind"], paused["status"], paused["requests"], paused["attempts"]) == (
        "pause",
        "requested",
        1,
        0,
    )
    # One change in flight at a time.
    assert problem(await decide(t, c)) == (409, "decision_in_flight")
    assert await run(t, test_db, s3_store, paused) == "executed"
    done = await t.call("viewer", "GET", f"/ad-decisions/{paused['id']}")
    assert done.status_code == 200, done.text
    out = done.json()
    today = datetime.now(UTC).astimezone(ZoneInfo(ZONE)).date()
    assert (out["status"], out["attempts"], out["evaluate_after"]) == (
        "executed",
        1,
        (today + timedelta(days=7)).isoformat(),
    )
    assert out["executed_at"]
    after = await shown(t, c)
    assert (after["status"], after["version"]) == ("paused", c["version"] + 1)
    assert after["reason"].startswith("Paused: CPC doubled")
    assert await status_on_platform(test_db, t, account, c["platform_ref"]) == "paused"
    # Done: another attempt changes nothing.
    assert await run(t, test_db, s3_store, paused) == "executed"

    # Paused already: another pause is refused, and an old version too.
    assert problem(await decide(t, after)) == (409, "not_active")
    assert problem(await decide(t, c, kind="resume")) == (409, "version_conflict")
    r = await decide(t, after, kind="resume")
    assert r.status_code == 201, r.text
    resumed = r.json()
    assert await run(t, test_db, s3_store, resumed) == "executed"
    again = await shown(t, c)
    assert (again["status"], again["reason"]) == ("active", None)
    assert await status_on_platform(test_db, t, account, c["platform_ref"]) == "active"
    assert problem(await decide(t, again, kind="resume")) == (409, "not_paused")

    listed = await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/decisions")
    assert [(d["kind"], d["status"]) for d in listed.json()] == [
        ("launch", "executed"),
        ("pause", "executed"),
        ("resume", "executed"),
    ]
    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = list(
            await session.scalars(
                select(ActionRequest)
                .where(ActionRequest.target_ref["ad_campaign_id"].astext == c["id"])
                .order_by(ActionRequest.created_at, ActionRequest.id)
            )
        )
        assert [(a.action_type, a.requester_type, a.decision) for a in asked] == [
            ("ads.create_campaign", "user", "allow"),
            ("ads.pause", "user", "allow"),
            ("ads.resume", "user", "allow"),
        ]
        # A pause or resume holds no budget: it states no spend.
        assert [a.estimated_cost_minor for a in asked[1:]] == [None, None]
        assert asked[1].payload == {"campaign_ref": c["platform_ref"]}
        kinds = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(paused["id"]))
                .order_by(AuditEvent.seq)
            )
        )
        assert kinds == ["ads.decision.requested", "ads.decision.executed"]
        events = list(
            await session.scalars(
                select(OutboxEvent.event_type)
                .where(OutboxEvent.entity_id == UUID(c["id"]))
                .order_by(OutboxEvent.occurred_at, OutboxEvent.id)
            )
        )
        assert events[-2:] == ["ads.campaign.paused", "ads.campaign.resumed"]


async def test_a_decision_states_why_what_it_rests_on_and_what_it_expects(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store)
    incomplete: list[dict[str, Any]] = [
        {"rationale": "too short"},
        {"data_refs": []},
        {"data_refs": ["a blog post"]},
        {"expected_outcome": {"kpi_key": "cpc", "direction": "decrease", "within_days": 7}},
        {"expected_outcome": None},
        {"kind": "budget_change"},
    ]
    for bad in incomplete:
        r = await decide(t, c, **bad)
        assert r.status_code == 422, (bad, r.text)
    assert problem(await decide(t, c, data_refs=["ad_campaign:" + t.brand])) == (
        422,
        "unknown_data_ref",
    )
    outcome = why()["expected_outcome"] | {"kpi_key": "not_a_kpi"}
    assert problem(await decide(t, c, expected_outcome=outcome)) == (422, "unknown_kpi")
    _, draft = await drafted(t, test_db)
    assert problem(await decide(t, draft)) == (409, "not_active")
    assert (await shown(t, c))["status"] == "active"


async def test_a_pause_refuses_a_resume_but_never_a_pause(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db, limit_minor=100_000_000)
    account, c = await running(t, test_db, s3_store)
    _, other = await running(t, test_db, s3_store)
    # The other campaign is paused, and its resume asked for, before the pause.
    first = (await decide(t, other)).json()
    assert await run(t, test_db, s3_store, first) == "executed"
    queued = (await decide(t, await shown(t, other), kind="resume")).json()
    assert queued["status"] == "requested"
    r = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "brand", "brand_id": t.brand, "reason": "Card fraud alert"},
        headers=auth(t.subs["owner"]),
    )
    assert r.status_code == 201, r.text
    # A pause decision is a safety action: it runs under the pause.
    paused = (await decide(t, c)).json()
    assert await run(t, test_db, s3_store, paused) == "executed"
    assert await status_on_platform(test_db, t, account, c["platform_ref"]) == "paused"
    # A resume is refused at once, and the campaign stays paused.
    r = await decide(t, await shown(t, c), kind="resume")
    assert r.status_code == 201, r.text
    refused = r.json()
    assert refused["status"] == "rejected"
    assert "paused at brand scope" in refused["reason"]
    assert (await shown(t, c))["status"] == "paused"
    # The resume allowed before the pause is refused when it runs.
    assert await run(t, test_db, s3_store, queued) == "failed"
    out = (await t.call("viewer", "GET", f"/ad-decisions/{queued['id']}")).json()
    assert "paused at brand scope" in out["reason"]
    assert (await shown(t, other))["status"] == "paused"


async def test_a_lost_answer_is_asked_again_and_read_before_it_is_sent(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    sim: _SimulatedAds = twin()
    real = sim.execute
    sent: list[str] = []

    async def lose_once(platform_account: Any, action: ApprovedAction) -> ExecutionResult:
        sent.append(action.action_type)
        done = await real(platform_account, action)
        if len(sent) == 1:
            raise TransientError("simulated timeout after the campaign was paused")
        return done

    monkeypatch.setattr(sim, "execute", lose_once)
    d = (await decide(t, c)).json()
    assert await run(t, test_db, s3_store, d) == "requested"
    lost = (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()
    assert (lost["status"], lost["attempts"]) == ("requested", 1)
    assert lost["reason"].startswith("Outcome unknown")
    assert (await shown(t, c))["status"] == "active"
    # The next attempt is a new request; the worker finds the campaign paused and sends
    # nothing.
    assert await run(t, test_db, s3_store, d) == "executed"
    assert sent == ["ads.pause"]
    after = (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()
    assert (after["requests"], after["attempts"]) == (2, 2)
    assert (await shown(t, c))["status"] == "paused"
    assert await status_on_platform(test_db, t, account, c["platform_ref"]) == "paused"


async def test_a_platform_refusal_leaves_the_campaign_as_it_was(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    d = (await decide(t, c)).json()
    # The ad account's sign-in is gone before it runs.
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        row.status = "expired"
    assert await run(t, test_db, s3_store, d) == "failed"
    out = (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()
    ref = account["account_ref"]
    assert out["reason"] == f"The {ref} account is expired: reconnect it, then decide again."
    assert (await shown(t, c))["status"] == "active"
    assert problem(await decide(t, await shown(t, c))) == (409, "integration_not_connected")


async def test_another_brand_sees_no_decision(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store)
    d = (await decide(t, c)).json()
    other = await team(client, test_db)
    r = await other.call("viewer", "GET", f"/ad-decisions/{d['id']}")
    assert r.status_code == 404
    r = await other.call(
        "marketer", "POST", f"/ad-campaigns/{c['id']}/decisions", why() | {"version": c["version"]}
    )
    assert r.status_code == 404
