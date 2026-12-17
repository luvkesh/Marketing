"""Automatic one-level demotion (backlog 8.4.2, AUTONOMY_POLICY.md §7): an incident lowers
autonomy by exactly one level where it happened, once per incident, recorded as set by the
system with the reason; nothing ever rises and L1 is the floor."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import outcomes
from mos.ads.models import AdCampaign, AdDecision
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance import autonomy, demotion, policy, policy_store
from mos.governance import service as governance
from mos.governance.catalog import ACTION_TYPES
from mos.governance.gateway import Requester
from mos.governance.models import ActionRequest, AutonomyDemotion, AutonomySetting
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, set_level, user_id_of
from tests.test_ad_launch import drafted
from tests.test_api_governance import Delegated, Org, publish, submit
from tests.test_calendar import team
from tests.test_connector_sync import connect, make_org, sync

BRAND = uuid4()
PUBLISH = demotion.Place("organic_social", "instagram", "content.publish")
AGENT = "d6.channel_specialist@1"


# --- the plan, as pure code ---------------------------------------------------------------


def test_one_level_down_at_the_place_and_l1_is_the_floor() -> None:
    settings_ = [autonomy.Proposed(4, department="organic_social")]
    steps, after = demotion.plan(settings_, BRAND, [PUBLISH])
    assert [(s.before, s.after) for s in steps] == [(4, 3)]
    assert autonomy.resolve(after, BRAND, "organic_social", "instagram", "content.publish") == 3
    # Elsewhere nothing moved.
    assert autonomy.resolve(after, BRAND, "organic_social", "facebook", "content.publish") == 4
    assert autonomy.resolve(after, uuid4(), "organic_social", "instagram", "content.publish") == 4
    # Nothing set means L1: there is nothing lower.
    assert demotion.plan([], BRAND, [PUBLISH]) == ([], [])


def test_places_leave_out_always_human_actions() -> None:
    found = demotion.places(["integration.revoke", "ads.pause", "experiment.start"], "meta")
    assert found == [
        demotion.Place("paid_media", "meta", "ads.pause"),
        demotion.Place("experimentation", "meta", "experiment.start"),
        demotion.Place("paid_media", "meta", "experiment.start"),
    ]


_DEPARTMENTS = ("organic_social", "paid_media", "community")
_CHANNELS = (None, "instagram", "meta")
_ACTIONS = (None, "content.publish", "ads.pause", "community.reply", "calendar.revise_future")
_scope = st.tuples(
    st.integers(1, 5),
    st.sampled_from((None, BRAND)),
    st.sampled_from((None, *_DEPARTMENTS)),
    st.sampled_from(_CHANNELS),
    st.sampled_from(_ACTIONS),
)


@settings(max_examples=300, deadline=None)
@given(
    st.lists(_scope, max_size=6, unique_by=lambda s: s[1:]),
    st.lists(
        st.tuples(
            st.sampled_from(_DEPARTMENTS), st.sampled_from(_CHANNELS), st.sampled_from(_ACTIONS)
        ),
        min_size=1,
        max_size=4,
    ),
)
def test_a_demotion_never_raises_a_level_anywhere(
    rows: list[tuple[Any, ...]], wanted: list[tuple[str, str | None, str | None]]
) -> None:
    before = [autonomy.Proposed(*r) for r in rows]
    asked = [demotion.Place(d, c, a) for d, c, a in wanted if a is not None]
    steps, after = demotion.plan(before, BRAND, asked)
    for action, found in ACTION_TYPES.items():
        for brand in (BRAND, uuid4()):
            # A department that cannot request the action never gets as far as autonomy.
            for department in sorted(found.departments):
                for channel in _CHANNELS:
                    old = autonomy.resolve(before, brand, department, channel, action)
                    new = autonomy.resolve(after, brand, department, channel, action)
                    assert new <= old
    for step in steps:
        p = step.place
        assert step.after < step.before
        assert step.after >= demotion.FLOOR
        assert autonomy.resolve(after, BRAND, p.department, p.channel, p.action_type) <= (
            step.before - 1
        )


# --- in the database -----------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def ad_campaign(client: AsyncClient, test_db: DbHandles) -> tuple[Org, AdCampaign]:
    """A drafted paid campaign, for decisions to point at."""
    t = await team(client, test_db)
    _, drafted_ = await drafted(t, test_db)
    owner = t.subs["owner"]
    org = Org(owner, UUID(t.org), UUID(t.brand), await user_id_of(client, owner))
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        campaign = await session.get(AdCampaign, UUID(drafted_["id"]))
    assert campaign is not None
    return org, campaign


async def level_at(test_db: DbHandles, org: Org, place: demotion.Place) -> int:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        return await governance.resolve_autonomy(
            session, org.brand_id, place.department, place.channel, place.action_type
        )


async def demote(
    test_db: DbHandles, org: Org, ref: str, *places: demotion.Place
) -> AutonomyDemotion | None:
    ctx = OrgContext(org.org_id, "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await demotion.demote(
            session,
            org.org_id,
            org.brand_id,
            demotion.Trigger("spend_discrepancy", ref, "spend went past the threshold"),
            places,
        )


async def count(test_db: DbHandles, org: Org, model: Any, kind: str) -> int:
    column = model.action if model is AuditEvent else model.event_type
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        n = await session.scalar(select(func.count()).select_from(model).where(column == kind))
    return int(n or 0)


@pytest.mark.integration
async def test_an_incident_demotes_once_by_the_system_and_owners_are_told(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await make_org(client)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 4, department="organic_social")
    ref = f"spend_check:{uuid7()}"
    done = await demote(test_db, org, ref, PUBLISH)
    assert done is not None
    assert [(c["before"], c["after"]) for c in done.changes] == [(4, 3)]
    assert await level_at(test_db, org, PUBLISH) == 3
    # The same incident again (a retried activity, an event delivered twice): nothing.
    assert await demote(test_db, org, ref, PUBLISH) is None
    assert await level_at(test_db, org, PUBLISH) == 3
    assert await count(test_db, org, AuditEvent, demotion.DEMOTED) == 1
    assert await count(test_db, org, OutboxEvent, demotion.DEMOTED) == 1

    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        setting = await session.get(AutonomySetting, UUID(done.changes[0]["setting_id"]))
    assert setting is not None
    assert (setting.set_by, setting.set_by_type) == (None, "system")
    assert setting.reason == "Lowered automatically: spend went past the threshold"

    r = await client.get(f"{org.base}/governance/autonomy", headers=auth(org.owner))
    assert r.status_code == 200
    shown = {s["id"]: s for s in r.json()["settings"]}
    assert shown[str(setting.id)]["set_by_type"] == "system"
    assert shown[str(setting.id)]["set_by"] is None
    r = await client.get(f"{org.base}/governance/autonomy/demotions", headers=auth(org.owner))
    assert r.status_code == 200, r.text
    [listed] = r.json()
    assert (listed["trigger_kind"], listed["trigger_ref"]) == ("spend_discrepancy", ref)
    assert listed["changes"][0]["after"] == 3

    # Another incident lowers again, down to L1 and no further.
    for _ in range(4):
        await demote(test_db, org, f"spend_check:{uuid7()}", PUBLISH)
    assert await level_at(test_db, org, PUBLISH) == 1
    r = await client.get(f"{org.base}/governance/autonomy/demotions", headers=auth(org.owner))
    assert [len(d["changes"]) for d in r.json()] == [0, 0, 1, 1, 1]
    assert await count(test_db, org, OutboxEvent, demotion.DEMOTED) == 3

    # Another organization sees none of it; a member of another brand neither.
    other = await make_org(client)
    r = await client.get(f"{other.base}/governance/autonomy/demotions", headers=auth(other.owner))
    assert r.json() == []
    limited, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer", [uuid4()])
    r = await client.get(f"{org.base}/governance/autonomy/demotions", headers=auth(limited))
    assert (r.status_code, r.json()) == (200, [])


async def _deny_goa(test_db: DbHandles, org: Org) -> None:
    rules = policy.RuleSet(
        rules=(
            policy.Rule.model_validate(
                {
                    "id": "no-goa",
                    "description": "No Goa posts",
                    "when": {"kind": "contains_terms", "terms": ["Goa"]},
                    "effect": "deny",
                }
            ),
        )
    )
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await policy_store.save(session, org.ctx(), rules)


@pytest.mark.integration
async def test_an_agent_asking_for_what_policy_denies_is_a_policy_incident(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await make_org(client)
    await _deny_goa(test_db, org)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 3, department="organic_social")
    agent = Requester("agent", AGENT)
    ports: dict[str, Any] = {"delegations": Delegated("content.publish")}
    done = await submit(test_db, org, publish(org, "goa-1"), agent, **ports)
    assert done.request.decision == "deny"
    assert await level_at(test_db, org, PUBLISH) == 2
    # The same request again is a replay: no new incident.
    again = await submit(test_db, org, publish(org, "goa-1"), agent, **ports)
    assert again.replayed
    assert await level_at(test_db, org, PUBLISH) == 2
    # A person's request denied by the same rule is no agent incident.
    await submit(test_db, org, publish(org, "goa-person"))
    assert await level_at(test_db, org, PUBLISH) == 2
    # An agent's request policy lets through is none either.
    await submit(test_db, org, publish(org, "jaipur", payload={"text": "Jaipur"}), agent, **ports)
    assert await level_at(test_db, org, PUBLISH) == 2
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = list(await session.scalars(select(AutonomyDemotion)))
    assert [(r.trigger_kind, r.trigger_ref) for r in rows] == [
        ("policy_incident", f"action_request:{done.request.id}")
    ]
    assert "no-goa" in rows[0].reason


async def _decision(
    session: AsyncSession,
    org: Org,
    campaign: AdCampaign,
    n: int,
    *,
    met: bool | None,
    agent: bool = True,
) -> AdDecision:
    req = ActionRequest(
        organization_id=org.org_id,
        brand_id=org.brand_id,
        requester_type="agent" if agent else "user",
        requester_ref="d8.paid_media@1" if agent else str(org.owner_id),
        department="paid_media",
        channel="meta",
        action_type="ads.budget_change",
        target_ref={},
        payload={},
        payload_hash="0" * 64,
        idempotency_key=f"budget-{uuid7()}",
        decision="allow",
        reasons=[],
        autonomy_level=5 if agent else None,
        policy_version="none",
    )
    session.add(req)
    await session.flush()
    d = AdDecision(
        organization_id=org.org_id,
        brand_id=org.brand_id,
        ad_campaign_id=campaign.id,
        kind="budget_change",
        change={"daily_budget_minor": 100_000},
        rationale="Spend more where the cost per lead is lowest.",
        data_refs=[f"ad_campaign:{campaign.id}"],
        expected_outcome={"kpi_key": "cpl", "direction": "decrease", "within_days": 3},
        observed_outcome={
            "met": met,
            "classification": "calculated" if met is not None else "unavailable",
        },
        status="evaluated",
        action_request_id=req.id,
        proposed_by_type="agent" if agent else "user",
        proposed_by_ref="d8.paid_media@1",
        evaluate_after=date(2026, 12, 1) + timedelta(days=n),
        executed_at=datetime.now(UTC),
    )
    session.add(d)
    await session.flush()
    return d


@pytest.mark.integration
async def test_two_autonomous_misses_in_a_row_demote_and_each_miss_counts_once(
    client: AsyncClient, test_db: DbHandles, ad_campaign: tuple[Org, AdCampaign]
) -> None:
    org, campaign = ad_campaign
    place = demotion.Place("paid_media", "meta", "ads.budget_change")
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 5, department="paid_media")
    ctx = OrgContext(org.org_id, "system", None)

    async def judged(n: int, met: bool | None, agent: bool = True) -> None:
        async with tenant_session(ctx, test_db.app_maker) as session:
            d = await _decision(session, org, campaign, n, met=met, agent=agent)
            await outcomes._second_miss(session, ctx, d)

    await judged(1, False)
    assert await level_at(test_db, org, place) == 5
    await judged(2, None)  # unavailable: neither a miss nor a break in the run
    await judged(3, False, agent=False)  # a person's decision is not autonomous
    assert await level_at(test_db, org, place) == 5
    await judged(4, False)
    assert await level_at(test_db, org, place) == 4
    # The fourth miss was counted with the first; the next alone is not a pair.
    await judged(5, False)
    assert await level_at(test_db, org, place) == 4
    await judged(6, True)
    await judged(7, False)
    assert await level_at(test_db, org, place) == 4
    await judged(8, False)
    assert await level_at(test_db, org, place) == 3


@pytest.mark.integration
async def test_an_expired_sign_in_demotes_what_agents_do_on_its_channel(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await make_org(client)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 3)
    account = await connect(client, org, suffix=":auth_expired")
    r = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert r.json()["code"] == "integration_expired"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        [row] = list(await session.scalars(select(AutonomyDemotion)))
    assert row.trigger_kind == "integration_anomaly"
    assert row.evidence[1] == f"integration_account:{account['id']}"
    assert row.changes
    assert {(c["channel"], c["before"], c["after"]) for c in row.changes} == {
        (account["channel"], 3, 2)
    }
    first = row.changes[0]
    place = demotion.Place(first["department"], account["channel"], first["action_type"])
    assert await level_at(test_db, org, place) == 2
    # Another channel keeps its level.
    other = demotion.Place(first["department"], "elsewhere", first["action_type"])
    assert await level_at(test_db, org, other) == 3
