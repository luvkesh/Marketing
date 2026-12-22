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


async def own_request(test_db: DbHandles, org: Org, key: str = "mine-1") -> Approval:
    """A request the owner asked for, waiting for approval (recorded by hand, as in
    tests/test_approvals.py)."""
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        mine = ActionRequest(
            organization_id=org.org_id,
            brand_id=org.brand_id,
            requester_type="user",
            requester_ref=str(org.owner_id),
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
    from sqlalchemy import text

    from tests.test_calendar import team
    from tests.test_content_briefs import entry, move, ready

    async for c in make_client(test_db):
        t = await team(c, test_db)
        mine = await ready(t, await entry(t), "owner")
        # Others in the team can approve content: the writer's tick is refused.
        ticked = await t.call(
            "owner",
            "POST",
            f"/briefs/{mine['id']}/status",
            {"status": "approved", "self_approve": True},
        )
        assert (ticked.status_code, ticked.json()["code"]) == (403, "other_approver_exists")
        assert (await t.call("owner", "GET", f"/briefs/{mine['id']}")).json()[
            "you_may_self_approve"
        ] is False

        # Everyone else leaves: the owner is now the only one who can approve.
        owner_id = await user_id_of(c, t.subs["owner"])
        async with test_db.owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE membership SET status = 'revoked'"
                    " WHERE organization_id = :org AND user_id <> :owner"
                ),
                {"org": t.org, "owner": owner_id},
            )
        shown = (await t.call("owner", "GET", f"/briefs/{mine['id']}")).json()
        assert shown["you_may_self_approve"] is True
        plain = await move(t, "owner", mine, "approved")
        assert (plain.status_code, plain.json()["code"]) == (403, "creator_cannot_approve")
        assert plain.json()["detail"] == {"only_approver": True}
        rejected = await t.call(
            "owner",
            "POST",
            f"/briefs/{mine['id']}/status",
            {"status": "rejected", "note": "No", "self_approve": True},
        )
        assert rejected.json()["code"] == "creator_cannot_approve"
        done = await t.call(
            "owner",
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
