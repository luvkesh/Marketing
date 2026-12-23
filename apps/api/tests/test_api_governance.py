from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.cli import _global_pause
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.governance import approvals, service
from mos.governance.gateway import IntegrationState, Requester
from mos.iam.permissions import permissions_for
from tests import helpers
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration


class Connected:
    """Stands in for the connector registry (2.5.1): every channel is connected."""

    async def state(
        self, session: AsyncSession, brand_id: UUID, channel: str | None, action_type: str
    ) -> IntegrationState:
        return "connected"


class Delegated:
    def __init__(self, *action_types: str) -> None:
        self.action_types = frozenset(action_types)

    def delegated(self, agent_ref: str) -> frozenset[str]:
        return self.action_types


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


class Org:
    def __init__(self, owner: str, org_id: UUID, brand_id: UUID, owner_id: UUID) -> None:
        self.owner, self.org_id, self.brand_id, self.owner_id = owner, org_id, brand_id, owner_id
        self.base = f"/api/v1/orgs/{org_id}"

    def ctx(self, role: str = "owner", brand_ids: frozenset[UUID] | None = None) -> OrgContext:
        return OrgContext(
            org_id=self.org_id,
            actor_type="user",
            actor_id=self.owner_id,
            user_id=self.owner_id,
            role=role,
            permissions=permissions_for(role),
            brand_ids=brand_ids,
        )


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    return Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))


def publish(org: Org, key: str = "post-1", **fields: Any) -> service.ActionRequestIn:
    return service.ActionRequestIn(
        **{
            "brand_id": org.brand_id,
            "action_type": "content.publish",
            "department": "organic_social",
            "channel": "instagram",
            "idempotency_key": key,
            "payload": {"text": "Monsoon fares to Goa"},
            **fields,
        }
    )


async def submit(
    test_db: DbHandles,
    org: Org,
    req: service.ActionRequestIn,
    requester: Requester | None = None,
    ctx: OrgContext | None = None,
    **ports: Any,
) -> service.Submitted:
    ctx = ctx or org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await service.submit(
            session,
            ctx,
            req,
            requester or service.user_requester(ctx),
            integrations=ports.get("integrations", Connected()),
            delegations=ports.get("delegations"),
            routine=ports.get("routine", False),
            open_approval=ports.get("open_approval", True),
        )


async def test_decisions_are_recorded_and_listed(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    allowed = await submit(test_db, org, publish(org))
    assert (allowed.request.decision, allowed.replayed) == ("allow", False)
    assert allowed.request.reasons == []
    assert len(allowed.request.payload_hash) == 64

    # Nothing is connected yet: the default directory refuses every external action.
    refused = await submit(
        test_db, org, publish(org, "post-2"), integrations=service.NoIntegrations()
    )
    assert refused.request.decision == "deny"
    assert [r["code"] for r in refused.request.reasons] == ["integration_not_connected"]

    r = await client.get(
        f"{org.base}/brands/{org.brand_id}/action-requests", headers=auth(org.owner)
    )
    assert r.status_code == 200, r.text
    assert [(a["idempotency_key"], a["decision"]) for a in r.json()] == [
        ("post-2", "deny"),
        ("post-1", "allow"),
    ]
    denied_only = await client.get(
        f"{org.base}/brands/{org.brand_id}/action-requests?decision=deny", headers=auth(org.owner)
    )
    assert [a["reasons"][0]["step"] for a in denied_only.json()] == ["integration"]
    # Filtered on the server by who asked (r1-N1: Home asks for the AI's only).
    by_people = await client.get(
        f"{org.base}/brands/{org.brand_id}/action-requests?requester_type=user",
        headers=auth(org.owner),
    )
    assert len(by_people.json()) == 2
    by_agents = await client.get(
        f"{org.base}/brands/{org.brand_id}/action-requests?requester_type=agent",
        headers=auth(org.owner),
    )
    assert by_agents.json() == []

    audit = await client.get(f"{org.base}/audit", headers=auth(org.owner))
    actions = [e["action"] for e in audit.json()["items"]]
    assert actions.count("governance.action.decided") == 2


async def test_idempotency_replays_and_refuses_changed_content(
    test_db: DbHandles, org: Org
) -> None:
    first = await submit(test_db, org, publish(org, "same-key"))
    again = await submit(test_db, org, publish(org, "same-key"))
    assert again.replayed
    assert again.request.id == first.request.id
    with pytest.raises(ProblemError) as changed:
        await submit(test_db, org, publish(org, "same-key", payload={"text": "different"}))
    assert changed.value.code == "idempotency_conflict"


async def test_pause_takes_effect_on_the_next_request(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    h = auth(org.owner)
    r = await client.post(
        f"{org.base}/governance/pauses",
        json={"scope_type": "channel", "scope_key": "instagram", "reason": "bad creative live"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    pause_id = r.json()["id"]
    same = await client.post(
        f"{org.base}/governance/pauses",
        json={"scope_type": "channel", "scope_key": "instagram", "reason": "again"},
        headers=h,
    )
    assert (same.status_code, same.json()["id"]) == (200, pause_id)

    paused = await submit(test_db, org, publish(org, "p-1"))
    assert paused.request.reasons[-1]["message"] == "actions are paused at channel scope"
    # Other channels keep running.
    other = await submit(test_db, org, publish(org, "p-2", channel="facebook"))
    assert other.request.decision == "allow"

    listed = (await client.get(f"{org.base}/governance/pauses", headers=h)).json()
    assert (listed["global_pause"], [p["id"] for p in listed["pauses"]]) == (False, [pause_id])

    # Releasing lets agents act again: it needs a recent second factor, and nothing changes
    # without one.
    release = f"{org.base}/governance/pauses/{pause_id}/release"
    refused = await client.post(release, json={"reason": "fixed"}, headers=h)
    assert refused.status_code == 401
    assert refused.json()["code"] == "insufficient_user_authentication"
    assert refused.json()["detail"]["action"] == "governance.pause_release"
    still = (await client.get(f"{org.base}/governance/pauses", headers=h)).json()
    assert [p["id"] for p in still["pauses"]] == [pause_id]
    released = await client.post(
        release, json={"reason": "fixed"}, headers=auth(org.owner, mfa=True)
    )
    assert released.status_code == 200, released.text
    assert released.json()["released_by"] == str(org.owner_id)
    twice = await client.post(release, json={}, headers=h)
    assert twice.json()["code"] == "already_released"
    assert (await submit(test_db, org, publish(org, "p-3"))).request.decision == "allow"

    # The activity history says what was paused and why, and what was lifted.
    items = (await client.get(f"{org.base}/audit?limit=200", headers=h)).json()["items"]
    (paused_event,) = [e for e in items if e["action"] == "governance.pause.activated"]
    assert (paused_event["data"]["scope"], paused_event["data"]["key"]) == ("channel", "instagram")
    assert paused_event["data"]["reason"] == "bad creative live"
    (lifted,) = [e for e in items if e["action"] == "governance.pause.released"]
    assert (lifted["data"]["key"], lifted["data"]["reason"]) == ("instagram", "fixed")


@pytest.mark.parametrize(
    ("pause", "fields", "paused"),
    [
        ({"scope_type": "org"}, {}, "org"),
        ({"scope_type": "brand", "brand_id": "BRAND"}, {}, "brand"),
        ({"scope_type": "department", "scope_key": "organic_social"}, {}, "department"),
        ({"scope_type": "department", "scope_key": "paid_media"}, {}, None),
        (
            {"scope_type": "campaign", "brand_id": "BRAND", "scope_key": "c-9"},
            {"target_ref": {"campaign_id": "c-9"}},
            "campaign",
        ),
        ({"scope_type": "campaign", "brand_id": "BRAND", "scope_key": "c-9"}, {}, None),
    ],
)
async def test_pause_scopes(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
    pause: dict[str, Any],
    fields: dict[str, Any],
    paused: str | None,
) -> None:
    body = {k: str(org.brand_id) if v == "BRAND" else v for k, v in pause.items()}
    r = await client.post(
        f"{org.base}/governance/pauses", json={**body, "reason": "testing"}, headers=auth(org.owner)
    )
    assert r.status_code == 201, r.text
    result = await submit(test_db, org, publish(org, **fields))
    if paused is None:
        assert result.request.decision == "allow"
    else:
        assert result.request.reasons[-1]["message"] == f"actions are paused at {paused} scope"


async def test_a_brand_pause_does_not_stop_other_brands(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    second = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    other_brand = UUID(second.json()["id"])
    await client.post(
        f"{org.base}/governance/pauses",
        json={"scope_type": "brand", "brand_id": str(other_brand), "reason": "rebrand"},
        headers=auth(org.owner),
    )
    assert (await submit(test_db, org, publish(org))).request.decision == "allow"
    blocked = await submit(test_db, org, publish(org, "x", brand_id=other_brand))
    assert blocked.request.decision == "deny"


async def test_global_pause_stops_every_organization(
    client: AsyncClient, test_db: DbHandles, org: Org, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MOS_MIGRATION_DATABASE_URL", test_db.owner_url)
    from mos.core.config import get_settings

    get_settings.cache_clear()
    try:
        await _global_pause(True, "incident 42", "ops@example.test")
        result = await submit(test_db, org, publish(org, "g-1"))
        assert result.request.reasons[-1]["message"] == "actions are paused at global scope"
        listed = await client.get(f"{org.base}/governance/pauses", headers=auth(org.owner))
        assert listed.json()["global_pause"] is True
    finally:
        await _global_pause(False, "resolved", "ops@example.test")
        get_settings.cache_clear()
    assert (await submit(test_db, org, publish(org, "g-2"))).request.decision == "allow"


async def test_the_app_cannot_lift_the_global_pause(test_db: DbHandles, org: Org) -> None:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await session.execute(text("SELECT count(*) FROM platform_pause"))
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(org.ctx(), test_db.app_maker) as session:
            await session.execute(text("UPDATE platform_pause SET released_at = now()"))


async def test_autonomy_resolution(test_db: DbHandles, org: Org) -> None:
    ctx = org.ctx()

    async def level(action_type: str, department: str, channel: str | None) -> int:
        async with tenant_session(ctx, test_db.app_maker) as session:
            return await service.resolve_autonomy(
                session, org.brand_id, department, channel, action_type
            )

    async def set_level(level: int, **scope: Any) -> None:
        async with tenant_session(ctx, test_db.app_maker) as session:
            await helpers.set_level(session, ctx, level, **scope)

    assert await level("content.publish", "organic_social", "instagram") == 1  # default
    await set_level(4, department="organic_social")
    await set_level(2, department="organic_social", channel="instagram")
    await set_level(5, department="content_strategy")
    await set_level(3, department="content_strategy", brand_id=org.brand_id)
    # Public-facing: the lowest enclosing level wins.
    assert await level("content.publish", "organic_social", "instagram") == 2
    assert await level("content.publish", "organic_social", "facebook") == 4
    # Internal: the most specific setting wins, even when it is lower... or higher.
    assert await level("calendar.revise_future", "content_strategy", None) == 3
    await set_level(5, department="content_strategy", brand_id=org.brand_id)
    assert await level("calendar.revise_future", "content_strategy", None) == 5
    # A change supersedes the previous setting for the same scope; history is kept.
    async with tenant_session(ctx, test_db.app_maker) as session:
        current = await service.current_autonomy(session)
        total = (await session.execute(text("SELECT count(*) FROM autonomy_setting"))).scalar()
    assert len(current) == 4
    assert total == 5


async def test_only_people_with_autonomy_manage_change_levels(test_db: DbHandles, org: Org) -> None:
    for ctx in (
        org.ctx("marketer"),
        OrgContext(
            org_id=org.org_id,
            actor_type="agent",
            actor_id=None,
            permissions=permissions_for("owner"),
        ),
    ):
        with pytest.raises(ProblemError) as refused:
            async with tenant_session(ctx, test_db.app_maker) as session:
                await service.set_autonomy(session, ctx, level=5)
        assert refused.value.status == 403


async def test_agent_requests_follow_autonomy(test_db: DbHandles, org: Org) -> None:
    bot = Requester("agent", "d6.channel_specialist@1")
    delegated = Delegated("content.publish")
    l1 = await submit(test_db, org, publish(org, "a-1"), bot, delegations=delegated)
    assert (l1.request.decision, l1.request.autonomy_level) == ("deny", 1)
    assert l1.request.reasons[-1]["code"] == "advisory_only"
    assert l1.request.requester_ref == "d6.channel_specialist@1"

    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await helpers.set_level(session, ctx, 3, department="organic_social")
    l3 = await submit(test_db, org, publish(org, "a-2"), bot, delegations=delegated)
    assert (l3.request.decision, l3.request.autonomy_level) == ("needs_approval", 3)
    # Without delegation the agent is refused before autonomy is considered.
    undelegated = await submit(test_db, org, publish(org, "a-3"), bot)
    assert undelegated.request.reasons[-1]["code"] == "not_delegated"
    # Agents can never connect integrations, whatever their level.
    connect = await submit(
        test_db,
        org,
        publish(org, "a-4", action_type="integration.connect", department="governance"),
        bot,
        delegations=Delegated("integration.connect"),
    )
    assert connect.request.reasons[-1]["code"] == "always_human"


async def test_routine_comes_from_the_submitting_module(test_db: DbHandles, org: Org) -> None:
    """calendar.revise_future runs alone only when its routine rule holds, at L5 too, and
    the calendar can keep a waiting change as its own proposal instead of an approval."""
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await helpers.set_level(session, ctx, 5, department="content_strategy")
    bot = Requester("agent", "d7.content_strategist@1")
    delegated = Delegated("calendar.revise_future")

    def revise(key: str) -> service.ActionRequestIn:
        return publish(
            org,
            key,
            action_type="calendar.revise_future",
            department="content_strategy",
            payload={"entry_id": "e-1", "topic": "Monsoon weekend"},
        )

    ahead = await submit(test_db, org, revise("c-1"), bot, delegations=delegated, routine=True)
    assert ahead.request.decision == "allow"
    near = await submit(test_db, org, revise("c-2"), bot, delegations=delegated)
    assert (near.request.decision, near.request.reasons[-1]["code"]) == (
        "needs_approval",
        "not_routine",
    )
    kept = await submit(
        test_db, org, revise("c-3"), bot, delegations=delegated, open_approval=False
    )
    assert kept.request.decision == "needs_approval"
    async with tenant_session(ctx, test_db.app_maker) as session:
        opened = await approvals.for_request(session, near.request.id)
        not_opened = await approvals.for_request(session, kept.request.id)
    assert opened is not None
    assert not_opened is None


async def test_a_spend_that_does_not_state_its_most_is_refused(
    test_db: DbHandles, org: Org
) -> None:
    # The budget ledger (7.1.2) holds the most a spend can cost; one that does not say is
    # refused at the budget step (tests/test_budget_reservations.py has the rest).
    result = await submit(
        test_db,
        org,
        publish(
            org,
            "ads-1",
            action_type="ads.budget_change",
            department="paid_media",
            channel="meta_ads",
            estimated_cost_minor=500_000,
            currency="INR",
        ),
    )
    assert result.request.reasons[-1]["code"] == "spend_unknown"
    with pytest.raises(ProblemError):
        await submit(test_db, org, publish(org, "ads-2", estimated_cost_minor=1))


@pytest.mark.parametrize(
    ("role", "status"), [("admin", 201), ("marketer", 403), ("analyst", 403), ("viewer", 403)]
)
async def test_who_can_pause(
    client: AsyncClient, test_db: DbHandles, org: Org, role: str, status: int
) -> None:
    member, _ = await add_member(test_db, org.org_id, org.owner_id, role)
    r = await client.post(
        f"{org.base}/governance/pauses",
        json={"scope_type": "org", "reason": "stop everything"},
        headers=auth(member),
    )
    assert r.status_code == status
    # Everyone in the organization can see pauses and autonomy.
    assert (
        await client.get(f"{org.base}/governance/pauses", headers=auth(member))
    ).status_code == 200
    autonomy = await client.get(f"{org.base}/governance/autonomy", headers=auth(member))
    assert autonomy.json() == {"default_level": 1, "settings": []}


async def test_brand_limited_admin_cannot_release_org_pauses(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    r = await client.post(
        f"{org.base}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(org.owner),
    )
    admin, _ = await add_member(test_db, org.org_id, org.owner_id, "admin", [org.brand_id])
    release = await client.post(
        f"{org.base}/governance/pauses/{r.json()['id']}/release", json={}, headers=auth(admin)
    )
    # The pause is listed to them, so they hear why they cannot lift it (t5-05).
    assert (release.status_code, release.json()["code"]) == (403, "all_brands_required")
    listed = await client.get(f"{org.base}/governance/pauses", headers=auth(admin))
    assert [p["id"] for p in listed.json()["pauses"]] == [r.json()["id"]]


async def test_brand_limited_members_see_only_their_brands_pauses(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """t5-04: a pause of a brand someone cannot open (reason, who, when) is not listed to
    them; the organization's and their own brands' pauses are."""
    other = await client.post(
        f"{org.base}/brands",
        json={"name": "Other brand", "timezone": "Asia/Kolkata"},
        headers=auth(org.owner),
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["id"]
    h = auth(org.owner)
    made = {}
    for key, body in (
        ("org", {"scope_type": "org", "reason": "everything"}),
        ("mine", {"scope_type": "brand", "brand_id": str(org.brand_id), "reason": "mine"}),
        ("other", {"scope_type": "brand", "brand_id": other_id, "reason": "secret supplier"}),
    ):
        r = await client.post(f"{org.base}/governance/pauses", json=body, headers=h)
        assert r.status_code == 201, r.text
        made[key] = r.json()["id"]
    for role in ("admin", "approver", "viewer"):
        member, _ = await add_member(test_db, org.org_id, org.owner_id, role, [org.brand_id])
        listed = await client.get(f"{org.base}/governance/pauses", headers=auth(member))
        ids = {p["id"] for p in listed.json()["pauses"]}
        assert ids == {made["org"], made["mine"]}, role
        assert "secret supplier" not in listed.text
    everyone = await client.get(f"{org.base}/governance/pauses", headers=h)
    assert {p["id"] for p in everyone.json()["pauses"]} == set(made.values())


async def test_pause_validation(client: AsyncClient, org: Org) -> None:
    h = auth(org.owner)
    for body in (
        {"scope_type": "org", "brand_id": str(org.brand_id), "reason": "x" * 5},
        {"scope_type": "brand", "reason": "missing brand"},
        {"scope_type": "department", "scope_key": "astrology", "reason": "unknown"},
        {"scope_type": "channel", "reason": "missing key"},
    ):
        r = await client.post(f"{org.base}/governance/pauses", json=body, headers=h)
        assert r.status_code == 422, body


async def test_other_organizations_see_nothing(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    r = await client.post(
        f"{org.base}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(org.owner),
    )
    await submit(test_db, org, publish(org))
    stranger = new_sub()
    other = await new_org(client, stranger)
    h = auth(stranger)
    other_base = f"/api/v1/orgs/{other['id']}"
    assert (await client.get(f"{other_base}/governance/pauses", headers=h)).json()["pauses"] == []
    release = await client.post(
        f"{other_base}/governance/pauses/{r.json()['id']}/release", json={}, headers=h
    )
    assert release.status_code == 404
    assert (await client.get(f"{org.base}/governance/pauses", headers=h)).status_code in (403, 404)
    other_brand = await first_brand(client, stranger, other["id"])
    listed = await client.get(f"{other_base}/brands/{other_brand}/action-requests", headers=h)
    assert listed.json() == []
    # The other organization is not paused by this one's org-wide pause.
    other_org = Org(
        stranger, UUID(other["id"]), UUID(other_brand), await user_id_of(client, stranger)
    )
    assert (await submit(test_db, other_org, publish(other_org))).request.decision == "allow"


async def test_decisions_are_append_only(test_db: DbHandles, org: Org) -> None:
    await submit(test_db, org, publish(org))
    for statement in (
        "UPDATE action_request SET decision = 'allow'",
        "DELETE FROM action_request",
        "DELETE FROM pause_switch",
        "DELETE FROM autonomy_setting",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(org.ctx(), test_db.app_maker) as session:
                await session.execute(text(statement))


async def test_action_type_catalogue_is_served(client: AsyncClient, org: Org) -> None:
    r = await client.get(f"{org.base}/governance/action-types", headers=auth(org.owner))
    by_key = {a["key"]: a for a in r.json()}
    assert by_key["integration.connect"]["always_human"] is True
    assert by_key["ads.create_campaign"]["never_routine"] is True
