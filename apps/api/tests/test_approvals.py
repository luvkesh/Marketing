"""Approvals (backlog 2.2.4): a ``needs_approval`` decision waits for a person, and a changed
payload voids the approval."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.governance import approvals, execution, service
from mos.governance.gateway import Requester
from mos.governance.models import ActionExecution, ActionRequest, Approval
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
from tests.test_execution_tokens import KEY, TTL, redeem

pytestmark = pytest.mark.integration

BOT = Requester("agent", "d6.channel_specialist@1")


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
    return org


async def ask(test_db: DbHandles, org: Org, key: str = "a-1", **fields: Any) -> ActionRequest:
    """An agent's publish request at L3: it needs approval."""
    submitted = await submit(
        test_db, org, publish(org, key, **fields), BOT, delegations=Delegated("content.publish")
    )
    assert submitted.request.decision == "needs_approval"
    return submitted.request


async def approval_of(test_db: DbHandles, org: Org, request: ActionRequest) -> Approval:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        row = await approvals.for_request(session, request.id)
        assert row is not None
        return row


async def decide(
    test_db: DbHandles, org: Org, approval_id: UUID, ctx: OrgContext | None = None, **kw: Any
) -> Approval:
    ctx = ctx or org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await approvals.decide(session, ctx, approval_id, **kw)


async def authorize(
    test_db: DbHandles, org: Org, request: ActionRequest, content: dict[str, Any]
) -> approvals.Authorized | ProblemError:
    """Like a workflow about to publish: it hashes the content it holds now."""
    ctx = org.ctx()
    current = service.payload_hash(publish(org, request.idempotency_key, payload=content))
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await approvals.authorize(session, ctx, request.id, current)


def problem(call: Any) -> str:
    with pytest.raises(ProblemError) as raised:
        call()
    return raised.value.code


async def test_needs_approval_opens_one_pending_approval(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    request = await ask(test_db, org)
    row = await approval_of(test_db, org, request)
    assert (row.status, row.payload_hash) == ("pending", request.payload_hash)
    assert row.required_permission == "approvals.decide"
    left = row.expires_at - datetime.now(UTC)
    assert timedelta(hours=47) < left <= timedelta(hours=48)
    # A replayed request does not open a second approval.
    await ask(test_db, org)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        assert len((await session.scalars(select(Approval))).all()) == 1
        events = (
            await session.scalars(select(OutboxEvent).where(OutboxEvent.entity_id == row.id))
        ).all()
    assert [e.event_type for e in events] == ["governance.approval.requested"]

    # Allowed and denied decisions open none.
    await submit(test_db, org, publish(org, "person-1"))
    r = await client.get(
        f"{org.base}/brands/{org.brand_id}/approvals?status=pending", headers=auth(org.owner)
    )
    assert r.status_code == 200, r.text
    [listed] = r.json()
    assert listed["id"] == str(row.id)
    assert listed["action_request"]["payload"] == {"text": "Monsoon fares to Goa"}
    assert listed["action_request"]["requester_ref"] == "d6.channel_specialist@1"
    assert [x["code"] for x in listed["action_request"]["reasons"]] == ["approval_required"]


async def test_approved_content_executes_once(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    request = await ask(test_db, org)
    row = await approval_of(test_db, org, request)
    approver, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    url = f"{org.base}/brands/{org.brand_id}/approvals/{row.id}/decision"
    r = await client.post(url, json={"decision": "approve"}, headers=auth(approver))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    # A retried click returns the same decision.
    again = await client.post(url, json={"decision": "approve"}, headers=auth(approver))
    assert (again.status_code, again.json()["decided_at"]) == (200, r.json()["decided_at"])
    changed_mind = await client.post(
        url, json={"decision": "reject", "comment": "on reflection"}, headers=auth(approver)
    )
    assert changed_mind.json()["code"] == "already_decided"

    authorized = await authorize(test_db, org, request, {"text": "Monsoon fares to Goa"})
    assert isinstance(authorized, approvals.Authorized)
    token = execution.issue(KEY, org.ctx(), authorized.request, TTL, authorized.approval)
    redeemed = await redeem(test_db, org, token)
    assert redeemed.action.payload_hash == request.payload_hash
    with pytest.raises(ProblemError) as used:
        await redeem(test_db, org, token)
    assert used.value.code == "token_used"

    audit = await client.get(f"{org.base}/audit", headers=auth(org.owner))
    actions = [e["action"] for e in audit.json()["items"]]
    assert {"governance.approval.requested", "governance.approval.approved"} <= set(actions)


async def test_pending_rejected_and_expired_approvals_do_not_execute(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    ctx = org.ctx()
    request = await ask(test_db, org)
    row = await approval_of(test_db, org, request)
    assert problem(lambda: execution.issue(KEY, ctx, request, TTL, row)) == "approval_pending"
    assert problem(lambda: execution.issue(KEY, ctx, request, TTL)) == "not_allowed"

    with pytest.raises(ProblemError) as no_reason:
        await decide(test_db, org, row.id, approve=False, comment="  ")
    assert no_reason.value.code == "validation_failed"
    rejected = await decide(test_db, org, row.id, approve=False, comment="Wrong fare")
    assert (rejected.status, rejected.comment) == ("rejected", "Wrong fare")
    assert problem(lambda: execution.issue(KEY, ctx, request, TTL, rejected)) == "approval_rejected"

    late = await ask(test_db, org, "a-2", payload={"text": "Late post"})
    overdue = await approval_of(test_db, org, late)
    later = overdue.expires_at + timedelta(seconds=1)
    with pytest.raises(ProblemError) as expired:
        await decide(test_db, org, overdue.id, approve=True, now=later)
    assert expired.value.code == "approval_expired"
    # Once overdue it shows as expired, before the timer marks it.
    async with tenant_session(ctx, test_db.app_maker) as session:
        shown = await session.scalars(
            select(Approval.id).where(approvals.with_status("expired", later))
        )
        assert shown.all() == [overdue.id]
    async with tenant_session(ctx, test_db.app_maker) as session:
        marked = await approvals.expire(session, ctx, overdue.id, now=later)
        assert marked is not None
        assert marked.status == "expired"
        # Expiring a decided approval changes nothing.
        unchanged = await approvals.expire(session, ctx, rejected.id, now=later)
        assert unchanged is not None
        assert unchanged.status == "rejected"
    # Once the timer marked it, deciding it still says it expired, not that someone decided it.
    for approve in (True, False):
        with pytest.raises(ProblemError) as closed:
            await decide(test_db, org, overdue.id, approve=approve, comment="Too late", now=later)
        assert closed.value.code == "approval_expired"
    with pytest.raises(ProblemError) as decided:
        await decide(test_db, org, rejected.id, approve=True)
    assert decided.value.code == "already_decided"
    r = await client.get(
        f"{org.base}/brands/{org.brand_id}/approvals?status=expired", headers=auth(org.owner)
    )
    assert [a["id"] for a in r.json()] == [str(overdue.id)]
    assert problem(lambda: execution.issue(KEY, ctx, late, TTL, marked)) == "approval_expired"


async def test_changed_payload_voids_the_approval(test_db: DbHandles, org: Org) -> None:
    request = await ask(test_db, org)
    row = await approval_of(test_db, org, request)
    approved = await decide(test_db, org, row.id, approve=True)
    # A token issued before the content changed ...
    token = execution.issue(KEY, org.ctx(), request, TTL, approved)

    changed = await authorize(test_db, org, request, {"text": "Monsoon fares to Goa from 999"})
    assert isinstance(changed, ProblemError)
    assert changed.code == "payload_changed"
    voided = await approval_of(test_db, org, request)
    assert voided.status == "void"
    assert voided.comment is not None
    # ... is refused, and so is the original content now.
    with pytest.raises(ProblemError) as refused:
        await redeem(test_db, org, token)
    assert refused.value.code == "approval_void"
    original = await authorize(test_db, org, request, {"text": "Monsoon fares to Goa"})
    assert isinstance(original, ProblemError)
    assert original.code == "approval_void"

    # A pending approval is voided too: nobody should approve stale content.
    pending = await ask(test_db, org, "a-2", payload={"text": "Draft"})
    stale = await authorize(test_db, org, pending, {"text": "Draft, edited"})
    assert isinstance(stale, ProblemError)
    assert (await approval_of(test_db, org, pending)).status == "void"
    # Deciding a void approval says so, not that someone decided it.
    pending_row = await approval_of(test_db, org, pending)
    with pytest.raises(ProblemError) as void:
        await decide(test_db, org, pending_row.id, approve=True)
    assert void.value.code == "approval_void"


async def test_who_may_decide(client: AsyncClient, test_db: DbHandles, org: Org) -> None:
    request = await ask(test_db, org)
    row = await approval_of(test_db, org, request)
    url = f"{org.base}/brands/{org.brand_id}/approvals/{row.id}/decision"
    marketer, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer")
    r = await client.post(url, json={"decision": "approve"}, headers=auth(marketer))
    assert r.status_code == 403
    elsewhere, _ = await add_member(
        test_db, org.org_id, org.owner_id, "approver", brand_ids=[UUID(int=7)]
    )
    r = await client.post(url, json={"decision": "approve"}, headers=auth(elsewhere))
    assert r.status_code in (403, 404)
    second = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    other_brand = second.json()["id"]
    wrong_brand = f"{org.base}/brands/{other_brand}/approvals/{row.id}/decision"
    r = await client.post(wrong_brand, json={"decision": "approve"}, headers=auth(org.owner))
    assert r.status_code == 404

    agent = OrgContext(
        org_id=org.org_id,
        actor_type="agent",
        actor_id=UUID(int=9),
        role="owner",
        permissions=permissions_for("owner"),
    )
    with pytest.raises(ProblemError) as not_a_person:
        await decide(test_db, org, row.id, ctx=agent, approve=True)
    assert not_a_person.value.status == 403

    # The person who asked for an action cannot approve it. People's own requests need no
    # approval yet (policy rules, 2.4.4), so this one is recorded by hand.
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        mine = ActionRequest(
            organization_id=org.org_id,
            brand_id=org.brand_id,
            requester_type="user",
            requester_ref=str(org.owner_id),
            department="organic_social",
            action_type="content.publish",
            payload={"text": "Mine"},
            payload_hash="0" * 64,
            idempotency_key="mine-1",
            decision="needs_approval",
            policy_version="none",
        )
        session.add(mine)
        await session.flush()
        own = await approvals.open_for(session, ctx, mine)
    with pytest.raises(ProblemError) as own_request:
        await decide(test_db, org, own.id, approve=True)
    assert own_request.value.code == "requester_cannot_approve"


async def test_approval_binding_cannot_be_rewritten(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    await ask(test_db, org)
    for statement in (
        "UPDATE approval SET payload_hash = repeat('0', 64)",
        "UPDATE approval SET expires_at = now() + interval '1 year'",
        "UPDATE approval SET action_request_id = gen_random_uuid()",
        "DELETE FROM approval",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(org.ctx(), test_db.app_maker) as session:
                await session.execute(text(statement))

    stranger = new_sub()
    other = await new_org(client, stranger)
    other_brand = await first_brand(client, stranger, other["id"])
    listed = await client.get(
        f"/api/v1/orgs/{other['id']}/brands/{other_brand}/approvals", headers=auth(stranger)
    )
    assert listed.json() == []
    row = (
        await client.get(f"{org.base}/brands/{org.brand_id}/approvals", headers=auth(org.owner))
    ).json()[0]
    r = await client.post(
        f"/api/v1/orgs/{other['id']}/brands/{other_brand}/approvals/{row['id']}/decision",
        json={"decision": "approve"},
        headers=auth(stranger),
    )
    assert r.status_code == 404


async def test_an_approved_request_shows_what_became_of_it(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """Waiting until it runs, running, then done only once the platform confirmed it."""
    request = await ask(test_db, org, key="outcome-1")
    row = await approval_of(test_db, org, request)
    listing = f"{org.base}/brands/{org.brand_id}/approvals"

    async def outcome(status: str) -> dict[str, Any] | None:
        r = await client.get(f"{listing}?status={status}", headers=auth(org.owner))
        assert r.status_code == 200, r.text
        (found,) = [a for a in r.json() if a["id"] == str(row.id)]
        return found["outcome"]  # type: ignore[no-any-return]

    # Nothing has been decided: there is no outcome to show.
    assert await outcome("pending") is None

    approver, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    url = f"{listing}/{row.id}/decision"
    r = await client.post(url, json={"decision": "approve"}, headers=auth(approver))
    assert r.status_code == 200, r.text
    # Approved is not done: nothing has been carried out yet.
    waiting = await outcome("approved")
    assert waiting == {
        "state": "waiting",
        "finished_at": None,
        "platform_ref": None,
        "detail": None,
    }

    authorized = await authorize(test_db, org, request, {"text": "Monsoon fares to Goa"})
    assert isinstance(authorized, approvals.Authorized)
    token = execution.issue(KEY, org.ctx(), authorized.request, TTL, authorized.approval)
    redeemed = await redeem(test_db, org, token)
    running = await outcome("approved")
    assert running is not None
    assert running["state"] == "running"

    async def finish(**fields: Any) -> None:
        async with tenant_session(org.ctx(), test_db.app_maker) as session:
            run = await session.get(ActionExecution, redeemed.execution.id)
            assert run is not None
            for name, value in fields.items():
                setattr(run, name, value)
            run.finished_at = datetime.now(UTC)

    # Sent, but the platform has not confirmed it: not "done" (published means verified).
    await finish(
        status="succeeded",
        verified=False,
        verification_detail="not verified",
        platform_ref="post-1",
    )
    sent = await outcome("approved")
    assert sent is not None
    assert (sent["state"], sent["platform_ref"], sent["detail"]) == (
        "done_unverified",
        "post-1",
        "not verified",
    )

    await finish(verified=True, verification_detail="seen on the platform")
    done = await outcome("approved")
    assert done is not None
    assert (done["state"], done["detail"]) == ("done", "seen on the platform")
    assert done["finished_at"] is not None


def _run(status: str, **fields: Any) -> ActionExecution:
    started = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    return ActionExecution(
        status=status,
        batch=fields.pop("batch", 0),
        started_at=started,
        finished_at=None if status == "executing" else started + timedelta(minutes=1),
        **fields,
    )


def test_outcome_of_batches_is_the_worst_of_them() -> None:
    assert approvals.outcome_of([]).state == "waiting"
    ok = _run("succeeded", verified=True, batch=1)
    assert approvals.outcome_of([ok]).state == "done"
    assert approvals.outcome_of([ok, _run("executing", batch=2)]).state == "running"
    failed = approvals.outcome_of([ok, _run("failed", error="rate limited", batch=2)])
    assert (failed.state, failed.detail) == ("failed", "rate limited")
    assert (
        approvals.outcome_of([ok, _run("unknown", error="timed out", batch=2)]).state == "unknown"
    )
    assert (
        approvals.outcome_of([ok, _run("succeeded", verified=False, batch=2)]).state
        == "done_unverified"
    )
