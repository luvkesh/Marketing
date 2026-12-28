"""Approving several low-risk requests at once (AUTONOMY_POLICY.md section 9): the rule
that says what is low-risk, and the all-or-none call."""

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy import text as text_

from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.governance import approvals
from mos.governance.catalog import ACTION_TYPES
from mos.governance.gateway import Requester
from mos.governance.models import ActionRequest, Approval
from mos.iam.permissions import permissions_for
from mos.outbox.models import OutboxEvent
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
    # A text post has no picture to show.
    assert one.json()["picture_version_id"] is None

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


# --- several people at once (speed hunt 3, t3 C2 and C8) --------------------------------
# Each side runs in its own session, so on its own database connection and transaction.


async def approver_ctx(client: AsyncClient, test_db: DbHandles, org: Org) -> OrgContext:
    sub, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    user_id = await user_id_of(client, sub)
    return OrgContext(
        org_id=org.org_id,
        actor_type="user",
        actor_id=user_id,
        user_id=user_id,
        role="approver",
        permissions=permissions_for("approver"),
    )


async def decisions(test_db: DbHandles, org: Org, approval_id: UUID) -> tuple[list[str], int]:
    """The decision audit events of one approval, in order, and its decided outbox events."""
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        actions = (
            await session.scalars(
                select(AuditEvent.action)
                .where(
                    AuditEvent.entity_type == "approval",
                    AuditEvent.entity_id == approval_id,
                    AuditEvent.action.in_(
                        ["governance.approval.approved", "governance.approval.rejected"]
                    ),
                )
                .order_by(AuditEvent.seq)
            )
        ).all()
        sent = (
            await session.scalars(
                select(OutboxEvent.id).where(
                    OutboxEvent.event_type == "governance.approval.decided",
                    OutboxEvent.entity_id == approval_id,
                )
            )
        ).all()
    return list(actions), len(sent)


async def until_waiting(test_db: DbHandles) -> None:
    """Until another connection of this database waits for a lock."""
    query = text_(
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    for _ in range(250):
        async with test_db.owner_engine.connect() as conn:
            if (await conn.execute(query)).scalar_one():
                return
        await asyncio.sleep(0.02)
    raise AssertionError("nobody waited for the lock")


@pytest.mark.integration
async def test_approving_together_never_overturns_a_rejection_made_at_the_same_moment(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    ids = [await post_waiting(test_db, org, f"r-{n}") for n in range(3)]
    first = min(ids)
    rejecter = await approver_ctx(client, test_db, org)
    together = await approver_ctx(client, test_db, org)
    rejected = asyncio.Event()
    release = asyncio.Event()

    async def reject() -> None:
        async with tenant_session(rejecter, test_db.app_maker) as session:
            await approvals.decide(session, rejecter, first, approve=False, comment="no")
            rejected.set()
            await release.wait()  # committed only once the other side waits for it

    async def approve_all() -> list[Approval]:
        await rejected.wait()
        async with tenant_session(together, test_db.app_maker) as session:
            return await approvals.approve_many(session, together, ids, brand_id=org.brand_id)

    rejecting = asyncio.create_task(reject())
    approving = asyncio.create_task(approve_all())
    await rejected.wait()
    await until_waiting(test_db)
    release.set()
    await rejecting
    with pytest.raises(ProblemError) as refused:
        await approving
    assert (refused.value.status, refused.value.code) == (409, "already_decided")
    assert refused.value.detail["approval_id"] == str(first)

    # All or none: the rejection stands and nothing else was approved.
    wanted = ["rejected" if i == first else "pending" for i in ids]
    assert await statuses(test_db, org, ids) == wanted
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        row = await session.get(Approval, first)
        assert row is not None
        assert (row.decided_by, row.comment) == (rejecter.user_id, "no")
    assert await decisions(test_db, org, first) == (["governance.approval.rejected"], 1)


@pytest.mark.integration
async def test_approving_together_and_a_single_decision_on_the_same_row_do_not_deadlock(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    ids = sorted([await post_waiting(test_db, org, f"d-{n}") for n in range(3)])
    single = await approver_ctx(client, test_db, org)
    together = await approver_ctx(client, test_db, org)
    locked = asyncio.Event()
    go_on = asyncio.Event()

    async def decide_last() -> None:
        # A single decision locks its row first and writes the audit chain after: hold the
        # row while approve-together starts, then finish the decision.
        async with tenant_session(single, test_db.app_maker) as session:
            await session.get(Approval, ids[-1], with_for_update=True)
            locked.set()
            await go_on.wait()
            await approvals.decide(session, single, ids[-1], approve=False, comment="no")

    async def approve_all() -> list[Approval]:
        await locked.wait()
        async with tenant_session(together, test_db.app_maker) as session:
            return await approvals.approve_many(session, together, ids, brand_id=org.brand_id)

    deciding = asyncio.create_task(decide_last())
    approving = asyncio.create_task(approve_all())
    await locked.wait()
    await until_waiting(test_db)
    go_on.set()
    await deciding  # a deadlock would fail one of the two here or below
    with pytest.raises(ProblemError) as refused:
        await approving
    assert (refused.value.status, refused.value.code) == (409, "already_decided")
    assert await statuses(test_db, org, ids) == ["pending", "pending", "rejected"]
    for approval_id in ids[:-1]:
        assert await decisions(test_db, org, approval_id) == ([], 0)
    assert await decisions(test_db, org, ids[-1]) == (["governance.approval.rejected"], 1)


@pytest.mark.integration
async def test_approving_the_same_ones_together_three_times_at_once_decides_each_once(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    ids = [await post_waiting(test_db, org, f"t-{n}") for n in range(5)]
    together = await approver_ctx(client, test_db, org)

    async def approve_all() -> list[Approval]:
        async with tenant_session(together, test_db.app_maker) as session:
            return await approvals.approve_many(session, together, ids, brand_id=org.brand_id)

    answers = await asyncio.gather(*(approve_all() for _ in range(3)))
    # The same click repeated is answered with the same decision, never decided again.
    for rows in answers:
        assert {(r.status, r.decided_by) for r in rows} == {("approved", together.user_id)}
    assert await statuses(test_db, org, ids) == ["approved"] * 5
    for approval_id in ids:
        assert await decisions(test_db, org, approval_id) == (["governance.approval.approved"], 1)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        report = await audit.verify_chain(session, org.org_id)
    assert report.ok


@pytest.mark.integration
async def test_a_waiting_post_names_its_first_picture(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    picture = UUID(int=9)
    media = [{"asset_version_id": str(picture), "sha256": "0" * 64, "mime": "image/png"}]
    made = await submit(
        test_db,
        org,
        publish(org, "pic-1", payload={"text": "Goa", "media": media}),
        BOT,
        delegations=Delegated("content.publish"),
    )
    base = f"{org.base}/brands/{org.brand_id}/approvals"
    listed = await client.get(f"{base}?status=pending", headers=auth(org.owner))
    [found] = [a for a in listed.json() if a["action_request"]["id"] == str(made.request.id)]
    assert found["picture_version_id"] == str(picture)
