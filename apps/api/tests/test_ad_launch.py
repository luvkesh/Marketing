"""Launching paid campaigns (backlog 7.4.2): a person launches a draft whose checks pass; the
Action Gateway decides then, holding the most it can cost; the campaign is made paused on
the platform, read back, turned on and verified. A lost answer is found in the ad account
before anything is sent again, and its hold is never held twice. What stops a launch before
anything was made leaves a draft to launch again, its launch decision keeping the outcome.
An agent's first spend on a new ad account waits for a person; while the platform learns
only a pause changes a campaign."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads import launch
from mos.ads.models import AdCampaign
from mos.audit.models import AuditEvent
from mos.budget import ledger
from mos.budget import service as budgets
from mos.budget.models import BudgetReservation
from mos.connectors import ads as ad_rules
from mos.connectors import registry
from mos.connectors.simulated.ads import _SimulatedAds
from mos.core.db import OrgContext, stepped_session, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.gateway import Requester
from mos.governance.models import ActionExecution, ActionRequest, AutonomySetting
from mos.iam.permissions import permissions_for
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, user_id_of
from tests.test_ad_campaigns import ZONE, body, draft, many, today
from tests.test_calendar import Team, problem, team
from tests.test_publications import approved_adaptation, connect
from tests.test_publish_engine import TOKENS
from tests.test_sends_survive_worker_stop import worker_stops_after_send

pytestmark = pytest.mark.integration

GOOGLE_AUDIENCE = {"locations": ["IN"], "age_min": 25, "age_max": 44}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def twin(platform: str = "simulated_meta_ads") -> _SimulatedAds:
    found = registry.connectors()[platform]
    assert isinstance(found, _SimulatedAds)
    return found


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def person(t: Team, who: str = "owner") -> OrgContext:
    user = await user_id_of(t.client, t.subs[who])
    return OrgContext(UUID(t.org), "user", user, user, who, permissions_for(who))


async def budget(t: Team, test_db: DbHandles, **fields: Any) -> None:
    values: dict[str, Any] = {
        "name": "Paid media",
        "period": "total",
        "starts_on": today(),
        "ends_on": today() + timedelta(days=60),
        "limit_minor": 10_000_000,
        "currency": "INR",
        "time_zone": ZONE,
        "brand_id": UUID(t.brand),
        **fields,
    }
    ctx = await person(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await budgets.create(session, ctx, budgets.BudgetIn(**values))


async def drafted(
    t: Team,
    test_db: DbHandles,
    platform: str = "simulated_meta_ads",
    ref: str | None = None,
    **fields: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    account = await connect(t, platform, ref or f"ads-{uuid7()}")
    adaptation = await approved_adaptation(t, test_db)
    if platform == "simulated_google_ads":
        # Google targets ages in its ranges and takes no languages here.
        fields.setdefault("audience", GOOGLE_AUDIENCE)
    r = await draft(t, body(account, adaptation, **fields))
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()["campaign"]
    return account, out


async def launched(t: Team, c: dict[str, Any], who: str = "marketer") -> Any:
    return await t.call(who, "POST", f"/ad-campaigns/{c['id']}/launch", {"version": c["version"]})


async def attempt(t: Team, test_db: DbHandles, store: S3ObjectStore, c: dict[str, Any]) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        done = await launch.attempt(session, system(t), store, TOKENS, UUID(c["id"]))
    return done.status


async def shown(t: Team, c: dict[str, Any]) -> dict[str, Any]:
    r = await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def requests_of(test_db: DbHandles, t: Team, c: dict[str, Any]) -> list[ActionRequest]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(ActionRequest)
            .where(ActionRequest.target_ref["ad_campaign_id"].astext == c["id"])
            .order_by(ActionRequest.created_at, ActionRequest.id)
        )
        return list(rows)


async def holds(test_db: DbHandles, t: Team, request_id: UUID) -> list[BudgetReservation]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await ledger.of_request(session, request_id)


async def audit_kinds(test_db: DbHandles, t: Team, entity: str) -> list[str]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id == UUID(entity))
            .order_by(AuditEvent.seq)
        )
        return list(rows)


async def test_a_launch_is_held_made_paused_read_back_and_turned_on(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await drafted(t, test_db)
    for who in ("viewer", "approver"):
        assert problem(await launched(t, c, who)) == (403, "forbidden")
    r = await launched(t, c)
    assert r.status_code == 200, r.text
    asked = r.json()
    assert (asked["status"], asked["launch_state"], asked["version"]) == (
        "launching",
        "queued",
        c["version"] + 1,
    )
    # Launching it twice is refused: it is no longer a draft.
    assert problem(await launched(t, asked)) == (409, "not_a_draft")
    [request] = await requests_of(test_db, t, c)
    assert (request.action_type, request.department, request.decision) == (
        "ads.create_campaign",
        "paid_media",
        "allow",
    )
    # The most it can cost by Meta's rules is what the gateway held.
    assert request.payload["spend"]["total_minor"] == c["most_minor"]
    assert request.estimated_cost_minor == c["most_minor"]
    key = request.payload["campaign_key"]
    [hold] = await holds(test_db, t, request.id)
    assert (hold.status, hold.amount_minor) == ("held", c["most_minor"])

    assert await attempt(t, test_db, s3_store, c) == "active"
    after = await shown(t, c)
    assert (after["status"], after["launch_state"], after["launch_attempts"]) == ("active", None, 1)
    assert after["platform_ref"]
    assert after["launched_at"]
    # The platform learns for seven days from the first day (the account's midnight).
    starts = datetime.combine(date.fromisoformat(c["first_day"]), time(0), ZoneInfo(ZONE))
    assert datetime.fromisoformat(after["learning_until"]) == starts + timedelta(days=7)
    [hold] = await holds(test_db, t, request.id)
    assert (hold.status, hold.campaign_ref) == ("committed", after["platform_ref"])
    decisions = await many(t, f"/ad-campaigns/{c['id']}/decisions")
    assert [(d["kind"], d["status"]) for d in decisions] == [("launch", "executed")]
    assert decisions[0]["action_request_id"] == str(request.id)
    assert (
        decisions[0]["evaluate_after"]
        == (date.fromisoformat(c["first_day"]) + timedelta(days=14)).isoformat()
    )

    sim = twin()
    assert sim.made(account["account_ref"]) == 1
    listed = await sim.campaigns(integrations.account_for(await _account(test_db, t, account)))
    [made] = [x for x in listed if x.ref == after["platform_ref"]]
    assert (made.status, made.tag, made.spend_cap_minor) == (
        "active",
        ad_rules.tag(key),
        c["most_minor"],
    )
    assert ad_rules.untagged(made.name) == c["name"]
    # Done: another attempt makes nothing more.
    assert await attempt(t, test_db, s3_store, c) == "active"
    assert sim.made(account["account_ref"]) == 1
    kinds = await audit_kinds(test_db, t, c["id"])
    assert kinds[-2:] == ["ads.campaign.launch_requested", "ads.campaign.launched"]
    async with tenant_session(system(t), test_db.app_maker) as session:
        events = await session.scalars(
            select(OutboxEvent.data).where(
                OutboxEvent.entity_id == UUID(c["id"]),
                OutboxEvent.event_type == launch.REQUESTED,
            )
        )
        assert [e["launch"] for e in events] == [1]


async def _account(test_db: DbHandles, t: Team, account: dict[str, Any]) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))


async def test_a_lost_answer_is_found_in_the_ad_account_before_anything_is_sent_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    ref = f"ads-{uuid7()}:lost"
    _, c = await drafted(t, test_db, ref=ref)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "unknown"
    lost = await shown(t, c)
    assert (lost["status"], lost["launch_state"]) == ("launching", "unknown")
    assert lost["reason"].startswith("Outcome unknown")
    assert await attempt(t, test_db, s3_store, c) == "active"
    after = await shown(t, c)
    assert after["status"] == "active"
    assert after["platform_ref"]
    assert twin().made(ref) == 1
    # Found by reading, not by asking again: one request, one hold, linked to the campaign.
    [request] = await requests_of(test_db, t, c)
    [hold] = await holds(test_db, t, request.id)
    assert (hold.status, hold.campaign_ref) == ("committed", after["platform_ref"])
    async with tenant_session(system(t), test_db.app_maker) as session:
        [ex] = await session.scalars(
            select(ActionExecution).where(ActionExecution.action_request_id == request.id)
        )
        assert (ex.status, ex.verified, ex.platform_ref) == (
            "succeeded",
            True,
            after["platform_ref"],
        )
        settled = await session.scalars(
            select(AuditEvent.action).where(AuditEvent.entity_id == ex.id).order_by(AuditEvent.seq)
        )
        assert list(settled) == ["governance.action.executed", "governance.action.settled"]


async def _stepped(t: Team, test_db: DbHandles, store: S3ObjectStore, c: dict[str, Any]) -> str:
    async with stepped_session(system(t), test_db.app_maker) as session:
        done = await launch.attempt(session, system(t), store, TOKENS, UUID(c["id"]), steps=True)
    return done.status


async def test_a_worker_stopped_mid_launch_is_found_not_launched_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t5-02: the platform made the campaign, then the worker was stopped before the
    answer was committed. The begun launch was kept, so the retry reads the ad account by
    the campaign's tag and finds it: one campaign, one hold."""
    await budget(t, test_db)
    account, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    with worker_stops_after_send(twin()) as took, pytest.raises(asyncio.CancelledError):
        await _stepped(t, test_db, s3_store, c)
    assert took == ["ads.create_campaign"]
    assert twin().made(account["account_ref"]) == 1
    assert await _stepped(t, test_db, s3_store, c) == "active"
    after = await shown(t, c)
    assert after["platform_ref"]
    assert twin().made(account["account_ref"]) == 1
    [request] = await requests_of(test_db, t, c)
    [hold] = await holds(test_db, t, request.id)
    assert (hold.status, hold.campaign_ref) == ("committed", after["platform_ref"])
    async with tenant_session(system(t), test_db.app_maker) as session:
        [ex] = await session.scalars(
            select(ActionExecution).where(ActionExecution.action_request_id == request.id)
        )
        assert (ex.status, ex.verified) == ("succeeded", True)


async def test_a_launch_whose_workflow_gave_up_is_a_draft_again_or_failed(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t5-01: a launch is never left "launching". One that never reached the ad account is
    a draft to launch again; one that may have is failed, for a person to look there."""
    await budget(t, test_db)
    _, never = await drafted(t, test_db)
    assert (await launched(t, never)).status_code == 200
    async with tenant_session(system(t), test_db.app_maker) as session:
        await launch.gave_up(session, system(t), UUID(never["id"]))
    after = await shown(t, never)
    assert (after["status"], after["reason"]) == ("draft", worker.GAVE_UP)
    _, begun = await drafted(t, test_db)
    assert (await launched(t, begun)).status_code == 200
    with worker_stops_after_send(twin()), pytest.raises(asyncio.CancelledError):
        await _stepped(t, test_db, s3_store, begun)
    async with tenant_session(system(t), test_db.app_maker) as session:
        await launch.gave_up(session, system(t), UUID(begun["id"]))
    after = await shown(t, begun)
    assert (after["status"], after["reason"]) == ("failed", worker.GAVE_UP_UNKNOWN)


async def test_the_worker_reads_before_it_makes_a_campaign_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """The connector worker's own read (``reconcile``): a second request for a campaign the
    platform made already finds it instead of making another."""
    await budget(t, test_db)
    ref = f"ads-{uuid7()}:lost"
    account, c = await drafted(t, test_db, ref=ref)
    owner = await person(t)
    async with tenant_session(owner, test_db.app_maker) as session:
        row = await session.get(AdCampaign, UUID(c["id"]))
        assert row is not None
        acct = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        payload = launch.payload_of(row, twin().rules)
        results = []
        for n in (1, 2):
            asked = await gateway.submit(
                session,
                owner,
                gateway.ActionRequestIn(
                    brand_id=UUID(t.brand),
                    action_type="ads.create_campaign",
                    department="paid_media",
                    idempotency_key=f"worker-{c['id']}:{n}",
                    payload=payload,
                    channel="meta_ads",
                    target_ref=launch.target_of(row, acct),
                ),
                gateway.user_requester(owner),
                integrations=integrations.AccountIntegrations(),
            )
            assert asked.request.decision == "allow"
            token = execution.issue(TOKENS.key, owner, asked.request, TOKENS.ttl_seconds, None)
            done = await worker.execute(
                session, owner, s3_store, TOKENS, token, account_id=acct.id, reconcile=n > 1
            )
            results.append((done.execution.status, done.execution.platform_ref))
    assert results[0][0] == "unknown"
    assert results[1][0] == "succeeded"
    assert results[1][1]
    assert twin().made(ref) == 1


async def test_a_refused_launch_leaves_a_draft_to_launch_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # No budget in INR yet: the gateway refuses, and the campaign is a draft again.
    _, c = await drafted(t, test_db)
    r = await launched(t, c)
    assert r.status_code == 200, r.text
    back = r.json()
    assert (back["status"], back["launch_state"]) == ("draft", None)
    assert back["reason"].startswith("Your controls stopped it")
    [refused] = await requests_of(test_db, t, c)
    assert (refused.decision, refused.reasons[-1]["code"]) == ("deny", "no_budget")
    decisions = await many(t, f"/ad-campaigns/{c['id']}/decisions")
    assert [(d["kind"], d["status"]) for d in decisions] == [
        ("launch", "rejected"),
        ("launch", "proposed"),
    ]
    assert decisions[0]["rationale"] == decisions[1]["rationale"]
    # With a budget, the same draft launches; its second launch is its own request.
    await budget(t, test_db)
    again = await launched(t, back)
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "launching"
    assert await attempt(t, test_db, s3_store, c) == "active"
    first, second = await requests_of(test_db, t, c)
    assert (first.idempotency_key, second.idempotency_key) == (
        f"ad-campaign:{c['id']}:1",
        f"ad-campaign:{c['id']}:2",
    )
    decisions = await many(t, f"/ad-campaigns/{c['id']}/decisions")
    assert [d["status"] for d in decisions] == ["rejected", "executed"]


async def test_a_platform_refusal_frees_the_hold_and_leaves_a_draft(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    # Google offers a campaign total budget for search, video and the like, not display.
    account, c = await drafted(
        t,
        test_db,
        "simulated_google_ads",
        objective="DISPLAY",
        budget_kind="lifetime",
        budget_minor=500_000,
    )
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "draft"
    after = await shown(t, c)
    assert after["reason"].startswith("Simulated Google Ads refused it: a campaign total budget")
    assert twin("simulated_google_ads").made(account["account_ref"]) == 0
    [request] = await requests_of(test_db, t, c)
    [hold] = await holds(test_db, t, request.id)
    assert (hold.status, hold.release_reason) == ("released", "failed")
    decisions = await many(t, f"/ad-campaigns/{c['id']}/decisions")
    assert [d["status"] for d in decisions] == ["failed", "proposed"]


async def test_a_launch_past_a_soft_budget_waits_for_an_approval(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db, limit_minor=1_000, hard=False)
    _, c = await drafted(t, test_db)
    r = await launched(t, c)
    assert (r.json()["status"], r.json()["launch_state"]) == ("launching", "awaiting_approval")
    assert await attempt(t, test_db, s3_store, c) == "awaiting_approval"
    [request] = await requests_of(test_db, t, c)
    owner = await person(t)
    async with tenant_session(owner, test_db.app_maker) as session:
        pending = await approvals.for_request(session, request.id)
        assert pending is not None
        await approvals.decide(session, owner, pending.id, approve=False, comment="Not now")
    assert await attempt(t, test_db, s3_store, c) == "draft"
    back = await shown(t, c)
    assert back["reason"] == "The approval was rejected."
    # Launched again and approved, it runs.
    assert (await launched(t, back)).status_code == 200
    _, second = await requests_of(test_db, t, c)
    async with tenant_session(owner, test_db.app_maker) as session:
        pending = await approvals.for_request(session, second.id)
        assert pending is not None
        await approvals.decide(session, owner, pending.id, approve=True, comment="Go")
    assert await attempt(t, test_db, s3_store, c) == "active"
    decisions = await many(t, f"/ad-campaigns/{c['id']}/decisions")
    assert [d["status"] for d in decisions] == ["rejected", "executed"]


async def test_failing_checks_and_other_launches_are_refused(
    t: Team, test_db: DbHandles, client: AsyncClient
) -> None:
    await budget(t, test_db)
    _, c = await drafted(t, test_db)
    assert problem(
        await t.call("marketer", "POST", f"/ad-campaigns/{c['id']}/launch", {"version": 9})
    ) == (409, "version_conflict")
    # A creative that is no longer approved fails its checks: nothing is asked.
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(AdCampaign, UUID(c["id"]))
        assert row is not None
        row.first_day = today() - timedelta(days=1)
    r = await launched(t, c)
    assert problem(r) == (409, "checks_failed")
    assert [x["code"] for x in r.json()["detail"]["checks"]] == ["starts_ahead"]
    assert await requests_of(test_db, t, c) == []
    # Another organization's people cannot see or launch it.
    other = await team(client, test_db)
    path = f"/api/v1/orgs/{t.org}/brands/{t.brand}/ad-campaigns/{c['id']}/launch"
    r = await client.post(path, json={"version": c["version"]}, headers=auth(other.subs["owner"]))
    assert r.status_code in (403, 404)


class _Delegated:
    def delegated(self, agent_ref: str) -> frozenset[str]:
        return frozenset({"ads.create_campaign"})


async def test_an_agent_s_first_spend_on_a_new_ad_account_waits_for_a_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db, limit_minor=100_000_000)
    account, c = await drafted(t, test_db)
    owner = await person(t)
    async with tenant_session(owner, test_db.app_maker) as session:
        assert owner.user_id is not None
        session.add(
            AutonomySetting(
                organization_id=owner.org_id,
                department="paid_media",
                level=5,
                set_by=owner.user_id,
            )
        )

    async def agent_asks(key: str) -> ActionRequest:
        async with tenant_session(system(t), test_db.app_maker) as session:
            row = await session.get(AdCampaign, UUID(c["id"]))
            assert row is not None
            acct = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
            asked = await gateway.submit(
                session,
                system(t),
                gateway.ActionRequestIn(
                    brand_id=UUID(t.brand),
                    action_type="ads.create_campaign",
                    department="paid_media",
                    idempotency_key=key,
                    payload={**launch.payload_of(row, twin().rules), "campaign_key": key},
                    channel="meta_ads",
                    target_ref=launch.target_of(row, acct),
                ),
                Requester("agent", "d8.paid_media@1"),
                integrations=integrations.AccountIntegrations(),
                delegations=_Delegated(),
            )
            return asked.request

    first = await agent_asks(f"agent-{uuid7()}")
    assert first.decision == "needs_approval"
    assert [r["code"] for r in first.reasons] == ["first_spend"]
    # Once a person launched a campaign on the account, an L5 agent's spend there runs.
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    later = await agent_asks(f"agent-{uuid7()}")
    assert (later.decision, later.reasons) == ("allow", [])


def test_only_a_pause_or_a_resume_changes_a_campaign_while_the_platform_learns() -> None:
    now = datetime(2027, 1, 10, 12, tzinfo=UTC)
    c = AdCampaign(learning_until=now + timedelta(hours=1))
    launch.changeable(c, "pause", now)
    launch.changeable(c, "resume", now)
    for kind in ("budget_change", "creative_swap", "audience_change"):
        with pytest.raises(ProblemError) as refused:
            launch.changeable(c, kind, now)
        assert (refused.value.status, refused.value.code) == (409, "learning_period")
    launch.changeable(c, "budget_change", now + timedelta(hours=1))
    launch.changeable(AdCampaign(learning_until=None), "budget_change", now)


async def ad_groups(t: Team, c: dict[str, Any], who: str = "viewer") -> list[dict[str, Any]]:
    r = await t.call(who, "GET", f"/ad-campaigns/{c['id']}/ad-groups")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def test_a_launch_makes_its_ad_set_and_ad_from_the_approved_creative(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """The ad set carries the draft's audience, the ad the approved adaptation's text and
    image, uploaded first; both are made paused and turned on with the campaign, and what is
    stored is what Meta reads back."""
    await budget(t, test_db)
    audience = {"locations": ["IN"], "age_min": 25, "age_max": 44, "genders": ["female"]}
    account, c = await drafted(t, test_db, audience=audience)
    assert await ad_groups(t, c) == []
    assert (await launched(t, c)).status_code == 200
    [request] = await requests_of(test_db, t, c)
    group_key = f"{request.payload['campaign_key']}:g1"
    assert request.payload["ad_group"]["key"] == group_key
    creative = request.payload["ad"]["creative"]
    assert (creative["adaptation_id"], creative["link"], creative["text"]) == (
        c["adaptation_id"],
        "https://example.com/monsoon",
        "Cool hills",
    )
    [image] = creative["images"]
    assert len(image["sha256"]) == 64
    assert await attempt(t, test_db, s3_store, c) == "active"

    [group] = await ad_groups(t, c)
    assert (group["status"], group["audience"]) == (
        "active",
        {
            "locations": ["IN"],
            "age_min": 25,
            "age_max": 44,
            "genders": ["female"],
            "languages": [],
            "interests": [],
        },
    )
    [ad] = group["ads"]
    [launch_decision] = await many(t, f"/ad-campaigns/{c['id']}/decisions")
    assert (ad["status"], ad["adaptation_id"], ad["decision_id"]) == (
        "active",
        c["adaptation_id"],
        launch_decision["id"],
    )
    [media] = ad["media"]
    assert (media["asset_version_id"], media["sha256"]) == (
        image["asset_version_id"],
        image["sha256"],
    )
    assert media["platform_ref"]
    after = await shown(t, c)
    reads = await twin().ad_groups(
        integrations.account_for(await _account(test_db, t, account)), after["platform_ref"]
    )
    [read] = reads
    assert (read.ref, read.tag, read.ads[0].ref, read.ads[0].image_refs) == (
        group["platform_ref"],
        ad_rules.tag(group_key),
        ad["platform_ref"],
        (media["platform_ref"],),
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        kinds = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id.in_([UUID(group["id"]), UUID(ad["id"])]))
            .order_by(AuditEvent.seq)
        )
        assert list(kinds) == ["ads.ad_group.recorded", "ads.ad.recorded"]
    # Another attempt records nothing twice.
    assert await attempt(t, test_db, s3_store, c) == "active"
    assert len(await ad_groups(t, c)) == 1
    # Another organization sees none of it.
    other = await team(t.client, test_db)
    r = await other.call("viewer", "GET", f"/ad-campaigns/{c['id']}/ad-groups")
    assert problem(r) == (404, "not_found")


async def test_a_lost_answer_finds_the_ad_set_and_ad_too(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    ref = f"ads-{uuid7()}:lost"
    _, c = await drafted(t, test_db, ref=ref)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "unknown"
    assert await attempt(t, test_db, s3_store, c) == "active"
    assert twin().made(ref) == 1
    [group] = await ad_groups(t, c)
    assert [a["status"] for a in group["ads"]] == ["active"]


async def test_a_google_search_campaign_gets_its_ad_group_with_its_audience(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """Google: the ad group with ages and genders as criteria and the countries as the
    campaign's locations. Responsive search ads need headlines and descriptions no approved
    creative format holds yet, so no ad is made (backlog 7.4.2 part 2, not built)."""
    await budget(t, test_db)
    audience = {"locations": ["IN", "AE"], "age_min": 25, "age_max": 54, "genders": ["male"]}
    _, c = await drafted(t, test_db, "simulated_google_ads", objective="SEARCH", audience=audience)
    assert (await launched(t, c)).status_code == 200
    [request] = await requests_of(test_db, t, c)
    assert "ad" not in request.payload
    assert await attempt(t, test_db, s3_store, c) == "active"
    [group] = await ad_groups(t, c)
    assert (group["status"], group["ads"], group["audience"]["locations"]) == (
        "active",
        [],
        ["AE", "IN"],
    )
    assert (group["audience"]["age_min"], group["audience"]["age_max"]) == (25, 54)
    assert group["platform_ref"].startswith("customers/")
