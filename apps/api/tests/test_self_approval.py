"""A one-person team approves its own request (ADR-030): only when nobody else who can see
the brand may decide it, only with the tick that says so, and the history marks it."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.governance import approvals
from mos.governance.models import ActionRequest, Approval
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    return Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))


async def own_request(
    test_db: DbHandles, org: Org, key: str = "mine-1", requester: UUID | None = None
) -> Approval:
    """A request the owner (or ``requester``) asked for, waiting for approval (recorded by
    hand, as in tests/test_approvals.py)."""
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        mine = ActionRequest(
            organization_id=org.org_id,
            brand_id=org.brand_id,
            requester_type="user",
            requester_ref=str(requester or org.owner_id),
            department="organic_social",
            action_type="content.publish",
            payload={"text": "Written by the owner"},
            payload_hash="0" * 64,
            idempotency_key=key,
            decision="needs_approval",
            policy_version="none",
        )
        session.add(mine)
        await session.flush()
        return await approvals.open_for(session, ctx, mine)


def decision_url(org: Org, approval_id: UUID) -> str:
    return f"{org.base}/brands/{org.brand_id}/approvals/{approval_id}/decision"


async def test_the_only_approver_approves_their_own_request_with_the_tick(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    row = await own_request(test_db, org)
    shown = await client.get(
        f"{org.base}/brands/{org.brand_id}/approvals/{row.id}", headers=auth(org.owner)
    )
    assert shown.json()["you_may_self_approve"] is True
    listed = await client.get(
        f"{org.base}/brands/{org.brand_id}/approvals", headers=auth(org.owner)
    )
    assert [a["you_may_self_approve"] for a in listed.json()] == [True]

    # Without the tick it is still refused, and the answer says the tick would do.
    plain = await client.post(
        decision_url(org, row.id), json={"decision": "approve"}, headers=auth(org.owner)
    )
    assert (plain.status_code, plain.json()["code"]) == (403, "requester_cannot_approve")
    assert plain.json()["detail"] == {"only_approver": True}

    done = await client.post(
        decision_url(org, row.id),
        json={"decision": "approve", "self_approve": True},
        headers=auth(org.owner),
    )
    assert done.status_code == 200, done.text
    body = done.json()
    assert (body["status"], body["self_approved"], body["you_may_self_approve"]) == (
        "approved",
        True,
        False,
    )
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        entry = await session.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.action == "governance.approval.approved", AuditEvent.entity_id == row.id
            )
            .order_by(AuditEvent.seq)
        )
    assert entry is not None
    assert entry.data["self_approved"] is True

    # Approving several at once never covers one's own request.
    other = await own_request(test_db, org, "mine-2")
    together = await client.post(
        f"{org.base}/brands/{org.brand_id}/approvals/approve-together",
        json={"approval_ids": [str(other.id)]},
        headers=auth(org.owner),
    )
    assert together.status_code in (403, 422)


async def test_the_asker_withdraws_their_own_request(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """Turning one's own request down is a withdrawal: allowed alone or not, with a reason,
    recorded as the asker's and audited as withdrawn (constraint 12 is about approving)."""
    row = await own_request(test_db, org)
    no_reason = await client.post(
        decision_url(org, row.id), json={"decision": "reject"}, headers=auth(org.owner)
    )
    assert (no_reason.status_code, no_reason.json()["code"]) == (422, "validation_failed")
    # Someone else could approve it: the asker may still take it back.
    await add_member(test_db, org.org_id, org.owner_id, "approver", [org.brand_id])
    done = await client.post(
        decision_url(org, row.id),
        json={"decision": "reject", "comment": "Not needed any more"},
        headers=auth(org.owner),
    )
    assert done.status_code == 200, done.text
    body = done.json()
    assert (body["status"], body["self_approved"], body["decided_by"]) == (
        "rejected",
        False,
        str(org.owner_id),
    )
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        entry = await session.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.action == "governance.approval.rejected", AuditEvent.entity_id == row.id
            )
            .order_by(AuditEvent.seq)
        )
    assert entry is not None
    assert entry.data["withdrawn"] is True
    assert "self_approved" not in entry.data


async def test_a_marketer_withdraws_their_own_request_but_decides_nothing_else(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """A requester without ``approvals.decide`` may still take their own request back, and
    only that: approving it, or turning down someone else's, stays refused."""
    marketer, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer", [org.brand_id])
    marketer_id = await user_id_of(client, marketer)
    theirs = await own_request(test_db, org, "theirs-1", requester=marketer_id)
    owners = await own_request(test_db, org, "owners-1")

    approve = await client.post(
        decision_url(org, theirs.id),
        json={"decision": "approve", "self_approve": True},
        headers=auth(marketer),
    )
    assert approve.status_code == 403
    others = await client.post(
        decision_url(org, owners.id),
        json={"decision": "reject", "comment": "Not mine to stop"},
        headers=auth(marketer),
    )
    assert others.status_code == 403
    no_reason = await client.post(
        decision_url(org, theirs.id), json={"decision": "reject"}, headers=auth(marketer)
    )
    assert (no_reason.status_code, no_reason.json()["code"]) == (422, "validation_failed")

    done = await client.post(
        decision_url(org, theirs.id),
        json={"decision": "reject", "comment": "Not needed any more"},
        headers=auth(marketer),
    )
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["decided_by"]) == ("rejected", str(marketer_id))
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        entry = await session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "governance.approval.rejected",
                AuditEvent.entity_id == theirs.id,
            )
        )
    assert entry is not None
    assert entry.data["withdrawn"] is True


async def test_withdrawing_stays_inside_the_organization_and_brand(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """Isolation: the asker's request cannot be reached through another organization or a
    brand the caller cannot see, and nobody else can withdraw it in their name."""
    marketer, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer", [org.brand_id])
    theirs = await own_request(
        test_db, org, "theirs-2", requester=await user_id_of(client, marketer)
    )
    body = {"decision": "reject", "comment": "Take it back"}

    # Another organization's owner, with that organization's own brand in the path.
    stranger = new_sub()
    other = await new_org(client, stranger)
    other_brand = await first_brand(client, stranger, other["id"])
    across = await client.post(
        f"/api/v1/orgs/{other['id']}/brands/{other_brand}/approvals/{theirs.id}/decision",
        json=body,
        headers=auth(stranger),
    )
    assert across.status_code == 404
    # The stranger with this organization's path is not a member.
    outside = await client.post(decision_url(org, theirs.id), json=body, headers=auth(stranger))
    assert outside.status_code in (403, 404)
    # A marketer of this organization who cannot see the brand.
    created = await client.post(
        f"{org.base}/brands", json={"name": "Second shop"}, headers=auth(org.owner)
    )
    second = UUID(created.json()["id"])
    elsewhere, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer", [second])
    blind = await client.post(decision_url(org, theirs.id), json=body, headers=auth(elsewhere))
    assert blind.status_code in (403, 404)
    # The request is still waiting.
    still = await client.get(
        f"{org.base}/brands/{org.brand_id}/approvals/{theirs.id}", headers=auth(org.owner)
    )
    assert still.json()["status"] == "pending"


async def test_someone_else_who_may_approve_takes_the_exception_away(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    row = await own_request(test_db, org)
    # Members who cannot approve, or cannot see this brand, leave the owner alone.
    created = await client.post(
        f"{org.base}/brands", json={"name": "Second shop"}, headers=auth(org.owner)
    )
    assert created.status_code == 201, created.text
    elsewhere = UUID(created.json()["id"])
    await add_member(test_db, org.org_id, org.owner_id, "viewer")
    await add_member(test_db, org.org_id, org.owner_id, "approver", [elsewhere])
    shown = await client.get(
        f"{org.base}/brands/{org.brand_id}/approvals/{row.id}", headers=auth(org.owner)
    )
    assert shown.json()["you_may_self_approve"] is True

    # An approver who can see the brand decides it instead.
    approver, _ = await add_member(test_db, org.org_id, org.owner_id, "approver", [org.brand_id])
    shown = await client.get(
        f"{org.base}/brands/{org.brand_id}/approvals/{row.id}", headers=auth(org.owner)
    )
    assert shown.json()["you_may_self_approve"] is False
    ticked = await client.post(
        decision_url(org, row.id),
        json={"decision": "approve", "self_approve": True},
        headers=auth(org.owner),
    )
    assert (ticked.status_code, ticked.json()["code"]) == (403, "other_approver_exists")
    plain = await client.post(
        decision_url(org, row.id), json={"decision": "approve"}, headers=auth(org.owner)
    )
    assert plain.json()["detail"] == {"only_approver": False}

    theirs = await client.post(
        decision_url(org, row.id), json={"decision": "approve"}, headers=auth(approver)
    )
    assert theirs.status_code == 200, theirs.text
    assert theirs.json()["self_approved"] is False


async def test_a_one_person_team_approves_its_own_brief(test_db: DbHandles) -> None:
    """With "Always ask a second person" on, an admin's own brief follows ADR-030."""
    from sqlalchemy import text

    from tests.test_calendar import team
    from tests.test_content_briefs import entry, move, ready

    async for c in make_client(test_db):
        t = await team(c, test_db)
        owner_id = await user_id_of(c, t.subs["owner"])
        t.subs["admin"], _ = await add_member(test_db, UUID(t.org), owner_id, "admin")
        async with test_db.owner_engine.begin() as conn:
            await conn.execute(
                text("UPDATE organization SET second_approver = true WHERE id = :org"),
                {"org": t.org},
            )
        mine = await ready(t, await entry(t), "admin")
        # Others in the team can approve content: the writer's tick is refused.
        ticked = await t.call(
            "admin",
            "POST",
            f"/briefs/{mine['id']}/status",
            {"status": "approved", "self_approve": True},
        )
        assert (ticked.status_code, ticked.json()["code"]) == (403, "other_approver_exists")
        assert (await t.call("admin", "GET", f"/briefs/{mine['id']}")).json()[
            "you_may_self_approve"
        ] is False
        # Everyone else leaves: the admin is now the only one who can approve.
        admin_id = await user_id_of(c, t.subs["admin"])
        async with test_db.owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE membership SET status = 'revoked'"
                    " WHERE organization_id = :org AND user_id <> :admin"
                ),
                {"org": t.org, "admin": admin_id},
            )
        shown = (await t.call("admin", "GET", f"/briefs/{mine['id']}")).json()
        assert shown["you_may_self_approve"] is True
        plain = await move(t, "admin", mine, "approved")
        assert (plain.status_code, plain.json()["code"]) == (403, "creator_cannot_approve")
        assert plain.json()["detail"] == {"only_approver": True}
        rejected = await t.call(
            "admin",
            "POST",
            f"/briefs/{mine['id']}/status",
            {"status": "rejected", "note": "No", "self_approve": True},
        )
        assert rejected.json()["code"] == "creator_cannot_approve"
        done = await t.call(
            "admin",
            "POST",
            f"/briefs/{mine['id']}/status",
            {"status": "approved", "self_approve": True},
        )
        assert done.status_code == 200, done.text
        assert (done.json()["status"], done.json()["self_approved"]) == ("approved", True)
        async with tenant_session(org_ctx(t.org), test_db.app_maker) as session:
            data = await session.scalar(
                select(AuditEvent.data)
                .where(
                    AuditEvent.action == "content_brief.approved",
                    AuditEvent.entity_id == UUID(mine["id"]),
                )
                .order_by(AuditEvent.seq)
            )
        assert data is not None
        assert data["self_approved"] is True


def org_ctx(org: str) -> OrgContext:
    return OrgContext(UUID(org), "system", None)
