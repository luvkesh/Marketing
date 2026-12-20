"""Approving several low-risk requests at once (AUTONOMY_POLICY.md section 9): the rule
that says what is low-risk, and the all-or-none call."""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.governance import approvals
from mos.governance.catalog import ACTION_TYPES
from mos.governance.gateway import Requester
from mos.governance.models import ActionRequest, Approval
from tests.conftest import DbHandles
from tests.helpers import (
    add_member,
    auth,
    first_brand,
    make_client,
    new_org,
    new_sub,
    set_level,
    user_id_of,
)
from tests.test_api_governance import Delegated, Org, publish, submit

BOT = Requester("agent", "d6.channel_specialist@1")
AUTONOMY = [{"step": "autonomy", "code": "approval_required", "message": "L3"}]


def asked(action_type: str = "content.publish", **fields: object) -> ActionRequest:
    return ActionRequest(
        **{
            "action_type": action_type,
            "reasons": AUTONOMY,
            "estimated_cost_minor": None,
            "decision": "needs_approval",
            **fields,
        }
    )


def test_low_risk_is_decided_from_the_catalogue_and_the_reasons() -> None:
    assert approvals.low_risk(asked())
    # No money, whatever the reasons say.
    for key, action in ACTION_TYPES.items():
        risky = action.financial or action.spends or action.never_routine or action.always_human
        assert approvals.low_risk(asked(key)) is not risky, key
    assert not approvals.low_risk(asked("ads.budget_change"))
    assert not approvals.low_risk(asked("whatsapp.broadcast"))
    assert not approvals.low_risk(asked("calendar.plan_month"))
    assert not approvals.low_risk(asked("no.such_action"))
    assert not approvals.low_risk(asked(estimated_cost_minor=1))
    # A policy rule or a budget asked for a person: decided on its own.
    rule = {"step": "policy", "code": "rule_matched", "message": "Fares need a second look"}
    assert not approvals.low_risk(asked(reasons=[*AUTONOMY, rule]))
    assert not approvals.low_risk(asked(reasons=[]))


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient, test_db: DbHandles) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    org = Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await set_level(session, ctx, 3, department="organic_social")
        await set_level(session, ctx, 3, department="paid_media")
    return org


async def post_waiting(test_db: DbHandles, org: Org, key: str) -> UUID:
    made = await submit(
        test_db,
        org,
        publish(org, key, payload={"text": f"Post {key}"}),
        BOT,
        delegations=Delegated("content.publish"),
    )
    assert made.request.decision == "needs_approval"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        row = await approvals.for_request(session, made.request.id)
        assert row is not None
        return row.id


async def statuses(test_db: DbHandles, org: Org, ids: list[UUID]) -> list[str]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(select(Approval).where(Approval.id.in_(ids)))
        by_id = {r.id: r.status for r in rows}
    return [by_id[i] for i in ids]


@pytest.mark.integration
async def test_low_risk_requests_are_approved_together(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    ids = [await post_waiting(test_db, org, f"p-{n}") for n in range(3)]
    base = f"{org.base}/brands/{org.brand_id}/approvals"
    listed = await client.get(f"{base}?status=pending", headers=auth(org.owner))
    assert [a["low_risk"] for a in listed.json()] == [True, True, True]
    one = await client.get(f"{base}/{ids[0]}", headers=auth(org.owner))
    assert (one.status_code, one.json()["id"], one.json()["low_risk"]) == (200, str(ids[0]), True)

    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    refused = await client.post(
        f"{base}/approve-together", json={"approval_ids": [str(ids[0])]}, headers=auth(viewer)
    )
    assert refused.status_code == 403

    approver, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    approver_id = await user_id_of(client, approver)
    r = await client.post(
        f"{base}/approve-together",
        json={"approval_ids": [str(i) for i in ids[:2]]},
        headers=auth(approver),
    )
    assert r.status_code == 200, r.text
    assert sorted(a["id"] for a in r.json()) == sorted(str(i) for i in ids[:2])
    assert {a["status"] for a in r.json()} == {"approved"}
    assert {a["decided_by"] for a in r.json()} == {str(approver_id)}
    assert await statuses(test_db, org, ids) == ["approved", "approved", "pending"]

    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        events = (
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.like("governance.approval.approved%"))
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert [e.action for e in events] == [
        "governance.approval.approved",
        "governance.approval.approved",
        "governance.approval.approved_together",
    ]
    # The same click again changes nothing.
    again = await client.post(
        f"{base}/approve-together",
        json={"approval_ids": [str(i) for i in ids[:2]]},
        headers=auth(approver),
    )
    assert again.status_code == 200


@pytest.mark.integration
async def test_one_refused_request_refuses_them_all(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    post = await post_waiting(test_db, org, "p-1")
    base = f"{org.base}/brands/{org.brand_id}/approvals"
    # An ad turned on again touches money: decided on its own.
    resume = await submit(
        test_db,
        org,
        publish(org, "ad-1", action_type="ads.resume", department="paid_media", channel="meta"),
        Requester("agent", "d7.media_buyer@1"),
        delegations=Delegated("ads.resume"),
    )
    assert resume.request.decision == "needs_approval"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        money = await approvals.for_request(session, resume.request.id)
        assert money is not None
    r = await client.post(
        f"{base}/approve-together",
        json={"approval_ids": [str(post), str(money.id)]},
        headers=auth(org.owner),
    )
    assert (r.status_code, r.json()["code"]) == (422, "not_low_risk")
    assert r.json()["detail"]["approval_id"] == str(money.id)
    assert await statuses(test_db, org, [post, money.id]) == ["pending", "pending"]

    for body in ([], [str(post), str(post)], [str(uuid4()) for _ in range(21)]):
        bad = await client.post(
            f"{base}/approve-together", json={"approval_ids": body}, headers=auth(org.owner)
        )
        assert bad.status_code == 422, body
    missing = await client.post(
        f"{base}/approve-together",
        json={"approval_ids": [str(post), str(uuid4())]},
        headers=auth(org.owner),
    )
    assert missing.status_code == 404
    assert await statuses(test_db, org, [post]) == ["pending"]

    # Another organization's approver cannot reach it, alone or together.
    stranger = new_sub()
    other = await new_org(client, stranger)
    other_brand = await first_brand(client, stranger, other["id"])
    theirs = f"/api/v1/orgs/{other['id']}/brands/{other_brand}/approvals"
    assert (await client.get(f"{theirs}/{post}", headers=auth(stranger))).status_code == 404
    crossed = await client.post(
        f"{theirs}/approve-together", json={"approval_ids": [str(post)]}, headers=auth(stranger)
    )
    assert crossed.status_code == 404
    assert await statuses(test_db, org, [post]) == ["pending"]
