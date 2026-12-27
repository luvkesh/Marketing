"""Publishing at the scheduled time (backlog 5.3.2, 5.3.3, 5.3.4), one attempt at a time, on
the simulated platforms: pre-publish QA, the gateway's pause check, verification by the
platform's read, reconciliation before any retry (so one publication makes one post), and
holds that say why."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors import registry
from mos.connectors.simulated.publishing import SimulatedPublisher
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.integrations.service import TokenConfig
from mos.outbox.models import OutboxEvent
from mos.publishing import engine
from mos.publishing.models import MAX_ATTEMPTS, Publication
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_publications import approved_adaptation, connect
from tests.test_qa_reviews import prohibit

pytestmark = pytest.mark.integration

TOKENS = TokenConfig(Settings(environment="ci").execution_token_key, 300)
LATER = datetime.now(UTC) + timedelta(days=2)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def twin(channel: str = "instagram") -> SimulatedPublisher:
    return cast("SimulatedPublisher", registry.get(f"simulated_{channel}"))


async def scheduled(
    t: Team, test_db: DbHandles, ref: str, adaptation: dict[str, Any] | None = None
) -> dict[str, Any]:
    a = adaptation or await approved_adaptation(t, test_db)
    account = await connect(t, "simulated_instagram", ref)
    when = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    body = {
        "adaptation_id": a["id"],
        "integration_account_id": account["id"],
        "scheduled_at": when,
        "idempotency_key": f"pub-{uuid4()}",
    }
    return await t.made("marketer", "POST", "/publications", body)


async def attempt(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    pub: dict[str, Any],
    now: datetime | None = None,
) -> engine.Attempt:
    """One attempt, by default a minute after the post's time as it is now."""
    ctx = OrgContext(UUID(t.org), "system", None)
    if now is None:
        async with tenant_session(ctx, test_db.app_maker) as session:
            due = await session.scalar(
                select(Publication.scheduled_at).where(Publication.id == UUID(pub["id"]))
            )
        assert due is not None
        now = due + timedelta(minutes=1)
    return await engine.attempt(test_db.app_maker, ctx, store, TOKENS, UUID(pub["id"]), now=now)


async def get(t: Team, pub: dict[str, Any]) -> dict[str, Any]:
    return await t.made("viewer", "GET", f"/publications/{pub['id']}", None)


async def executions(test_db: DbHandles, t: Team, pub: dict[str, Any]) -> list[str]:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        rows = await s.execute(
            select(ActionRequest.idempotency_key, ActionExecution.status)
            .join(ActionExecution, ActionExecution.action_request_id == ActionRequest.id)
            .where(ActionRequest.target_ref["publication_id"].astext == pub["id"])
            .order_by(ActionExecution.started_at)
        )
        return [f"{key.rsplit(':', 1)[1]}:{status}" for key, status in rows]


async def test_it_goes_out_at_its_time_once_and_verified(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    # Not due yet: nothing is sent.
    early = await attempt(t, test_db, s3_store, pub, now=datetime.now(UTC))
    assert (early.status, early.final) == ("scheduled", False)
    assert twin().sent(ref, pub["id"]) == 0

    done = await attempt(t, test_db, s3_store, pub)
    assert (done.status, done.final) == ("published", True)
    row = await get(t, pub)
    (post,) = twin().posts(ref, pub["id"])
    assert (row["external_id"], row["url"]) == (post, f"https://simulated.invalid/instagram/{post}")
    assert row["verified_at"] is not None
    assert row["attempts"] == 1
    assert await executions(test_db, t, pub) == ["1:succeeded"]
    stages = [
        r["stage"]
        for r in (
            await t.call(
                "viewer",
                "GET",
                f"/qa-reviews?subject_type=channel_adaptation&subject_id={row['adaptation_id']}",
            )
        ).json()
    ]
    assert stages[0] == "pre_publish"

    # Asked again (a replayed activity, a second workflow): nothing more is sent.
    again = await attempt(t, test_db, s3_store, pub)
    assert (again.status, again.final) == ("published", True)
    assert twin().sent(ref, pub["id"]) == 1


async def test_an_unknown_outcome_is_read_before_any_retry(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # The post is made but the answer is lost: the retry finds it and sends nothing.
    ref = f"ig-{uuid4().hex[:8]}:unknown"
    pub = await scheduled(t, test_db, ref)
    first = await attempt(t, test_db, s3_store, pub)
    assert (first.status, first.final, first.retry_after_seconds) == ("unknown", False, 30.0)
    assert (await get(t, pub))["reason"] == engine.NO_ANSWER
    second = await attempt(t, test_db, s3_store, pub)
    assert second.status == "published"
    assert twin().sent(ref, pub["id"]) == 1
    assert len(twin().posts(ref, pub["id"])) == 1
    # The read settles the lost send: no second request, and it went out on try 1.
    assert await executions(test_db, t, pub) == ["1:succeeded"]
    row = await get(t, pub)
    assert (row["attempts"], row["reason"]) == (1, engine.FOUND)

    # The first send never arrived: reading finds nothing, so it is sent once more.
    ref = f"ig-{uuid4().hex[:8]}:lost_once"
    pub = await scheduled(t, test_db, ref)
    assert (await attempt(t, test_db, s3_store, pub)).status == "unknown"
    assert (await attempt(t, test_db, s3_store, pub)).status == "published"
    assert twin().sent(ref, pub["id"]) == 2
    assert len(twin().posts(ref, pub["id"])) == 1

    # A transient error is treated the same way.
    ref = f"ig-{uuid4().hex[:8]}:transient_once"
    pub = await scheduled(t, test_db, ref)
    assert (await attempt(t, test_db, s3_store, pub)).status == "unknown"
    assert (await attempt(t, test_db, s3_store, pub)).status == "published"
    assert len(twin().posts(ref, pub["id"])) == 1


async def test_holds_and_failures_say_why(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    # The sign-in expired: the account is flagged, the publication held, people told.
    ref = f"ig-{uuid4().hex[:8]}:auth_expired"
    pub = await scheduled(t, test_db, ref)
    held = await attempt(t, test_db, s3_store, pub)
    assert (held.status, held.final) == ("held", True)
    row = await get(t, pub)
    assert row["reason"] == f"The {ref} sign-in expired: reconnect it, then reschedule."
    accounts = (await t.call("viewer", "GET", "/integrations")).json()
    assert [a["status"] for a in accounts if a["account_ref"] == ref] == ["expired"]
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        events = set(
            await s.scalars(
                select(OutboxEvent.event_type).where(
                    OutboxEvent.entity_id.in_([UUID(pub["id"]), UUID(accounts[0]["id"])])
                )
            )
        )
    assert {"publishing.publication.held", "integration.expired"} <= events
    # Rescheduling it after reconnecting releases the hold.
    moved = await t.call(
        "marketer",
        "POST",
        f"/publications/{pub['id']}/reschedule",
        {"scheduled_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
    )
    assert (moved.status_code, moved.json()["status"], moved.json()["reason"]) == (
        200,
        "scheduled",
        None,
    )

    # The platform refuses it: failed, in plain words (its own words are in the audit log).
    ref = f"ig-{uuid4().hex[:8]}:fail"
    pub = await scheduled(t, test_db, ref)
    failed = await attempt(t, test_db, s3_store, pub)
    assert (failed.status, (await get(t, pub))["reason"]) == (
        "failed",
        engine.REFUSED,
    )
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        kept = await s.scalar(
            select(AuditEvent.data).where(
                AuditEvent.entity_id == UUID(pub["id"]),
                AuditEvent.action == "publishing.publication.failed",
            )
        )
    assert kept is not None
    assert kept["error"] == "simulated rejection"

    # Rate limited: nothing posted, tried again later with a new gateway request.
    ref = f"ig-{uuid4().hex[:8]}:rate_limited"
    pub = await scheduled(t, test_db, ref)
    limited = await attempt(t, test_db, s3_store, pub)
    assert (limited.status, limited.final, limited.retry_after_seconds) == (
        "scheduled",
        False,
        30.0,
    )
    assert await executions(test_db, t, pub) == ["1:failed"]
    # Bug t4-4: the post says why it is late, each wait is counted, and a platform that
    # keeps refusing ends in a hold that says so (it waited silently forever).
    assert (await get(t, pub))["reason"].startswith(f"{ref} asked us to wait; trying again at ")
    for _ in range(MAX_ATTEMPTS - 2):
        again = await attempt(t, test_db, s3_store, pub)
        assert (again.status, again.final) == ("scheduled", False)
    last = await attempt(t, test_db, s3_store, pub)
    assert (last.status, last.final) == ("held", True)
    reason = (await get(t, pub))["reason"]
    assert reason.startswith(f"{ref} kept asking us to wait, so it was not posted: we tried ")
    assert reason.endswith("Schedule it again when you are ready.")
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        waits = list(
            await s.scalars(
                select(AuditEvent.data)
                .where(
                    AuditEvent.entity_id == UUID(pub["id"]),
                    AuditEvent.action == engine.RATE_LIMITED_EVENT,
                )
                .order_by(AuditEvent.seq)
            )
        )
    assert [w["waits"] for w in waits] == list(range(1, MAX_ATTEMPTS))
    # Waiting that long since the platform first asked: held too.
    ref = f"ig-{uuid4().hex[:8]}:rate_limited"
    pub = await scheduled(t, test_db, ref)
    assert (await attempt(t, test_db, s3_store, pub)).status == "scheduled"
    late = await attempt(t, test_db, s3_store, pub, now=LATER + engine.RATE_LIMIT_PATIENCE)
    assert (late.status, late.final) == ("held", True)

    # A pause after scheduling stops it at its time.
    a = await approved_adaptation(t, test_db)
    pub = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}", a)
    paused = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(t.subs["owner"]),
    )
    assert paused.status_code == 201, paused.text
    stopped = await attempt(t, test_db, s3_store, pub)
    assert (stopped.status, (await get(t, pub))["reason"]) == (
        "held",
        "actions are paused at org scope",
    )


async def test_pre_publish_qa_and_cancellation_stop_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref, other_ref = f"ig-{uuid4().hex[:8]}", f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    other = await scheduled(t, test_db, other_ref)

    cancel = await t.call("marketer", "POST", f"/publications/{other['id']}/cancel")
    assert cancel.status_code == 200
    gone = await attempt(t, test_db, s3_store, other)
    assert (gone.status, gone.final) == ("cancelled", True)
    assert twin().sent(other_ref, other["id"]) == 0

    # The rules changed after it was approved: the check on the day holds it.
    await prohibit(t, "hills")
    held = await attempt(t, test_db, s3_store, pub)
    assert held.status == "held"
    assert (await get(t, pub))["reason"] == 'Pre-publish QA failed: text: Prohibited term "hills"'
    assert twin().sent(ref, pub["id"]) == 0


async def ask_approval_for_posts(t: Team, client: AsyncClient) -> None:
    rules = [
        {
            "id": "posts",
            "description": "Every post needs approval",
            "scope": {"action_types": ["content.publish"]},
            # A missing number matches: every post.
            "when": {"kind": "number_above", "path": "not_there", "value": 0},
            "effect": "require_approval",
        }
    ]
    r = await client.put(
        f"/api/v1/orgs/{t.org}/governance/policies",
        json={"rules": rules},
        headers=auth(t.subs["owner"], mfa=True),
    )
    assert r.status_code == 201, r.text


async def pending(t: Team, test_db: DbHandles, pub: dict[str, Any]) -> list[Approval]:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        return list(
            await s.scalars(
                select(Approval)
                .join(ActionRequest, ActionRequest.id == Approval.action_request_id)
                .where(
                    Approval.status == "pending",
                    ActionRequest.target_ref["publication_id"].astext == pub["id"],
                )
            )
        )


async def decide(t: Team, test_db: DbHandles, pub: dict[str, Any], decision: str) -> None:
    (approval,) = await pending(t, test_db, pub)
    body = {"decision": decision, **({"comment": "not this"} if decision == "reject" else {})}
    r = await t.call("approver", "POST", f"/approvals/{approval.id}/decision", body)
    assert r.status_code == 200, r.text


async def test_a_lost_answer_under_an_approval_rule_is_read_not_asked_or_sent_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    # t4-1: the post is made but the answer is lost. The check reads the account: it needs
    # no new approval and sends nothing.
    await ask_approval_for_posts(t, client)
    ref = f"ig-{uuid4().hex[:8]}:unknown"
    pub = await scheduled(t, test_db, ref)
    assert pub["status"] == "awaiting_approval"
    await decide(t, test_db, pub, "approve")
    assert (await attempt(t, test_db, s3_store, pub)).status == "unknown"
    found = await attempt(t, test_db, s3_store, pub)
    assert (found.status, found.final) == ("published", True)
    assert await pending(t, test_db, pub) == []
    assert twin().sent(ref, pub["id"]) == 1
    assert len(twin().posts(ref, pub["id"])) == 1
    assert await executions(test_db, t, pub) == ["1:succeeded"]
    row = await get(t, pub)
    assert (row["attempts"], row["reason"]) == (1, engine.FOUND)


async def test_a_rejected_resend_is_held_only_when_nothing_went_out_and_can_be_asked_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    await ask_approval_for_posts(t, client)
    # The first send never arrived. The read finds nothing, so the resend is a new request
    # and needs its own approval.
    ref = f"ig-{uuid4().hex[:8]}:lost_once"
    pub = await scheduled(t, test_db, ref)
    await decide(t, test_db, pub, "approve")
    assert (await attempt(t, test_db, s3_store, pub)).status == "unknown"
    asked = await attempt(t, test_db, s3_store, pub)
    assert (asked.status, asked.final) == ("awaiting_approval", False)
    # The lost send is settled as not made, so a hold now is true (t4-2).
    assert await executions(test_db, t, pub) == ["1:failed"]
    # The new request says it is a resend after nothing was found, and the time it is for;
    # the post says why it waits (r2-N2, r2-N3).
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        targets = list(
            await s.scalars(
                select(ActionRequest.target_ref)
                .where(ActionRequest.target_ref["publication_id"].astext == pub["id"])
                .order_by(ActionRequest.created_at)
            )
        )
    assert [x.get("resend") for x in targets] == [None, engine.RESEND_LOST]
    assert all(x["scheduled_at"] == targets[0]["scheduled_at"] for x in targets)
    assert (await get(t, pub))["reason"] == engine.RESEND_WAITING
    await decide(t, test_db, pub, "reject")
    held = await attempt(t, test_db, s3_store, pub)
    assert (held.status, held.final) == ("held", True)
    assert (await get(t, pub))["reason"] == "The approval was rejected."
    assert twin().posts(ref, pub["id"]) == []

    # t4-3: "Try again" asks again with a new request instead of reusing the rejected one.
    moved = await t.call(
        "marketer",
        "POST",
        f"/publications/{pub['id']}/reschedule",
        {"scheduled_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
    )
    assert moved.status_code == 200, moved.text
    again = await attempt(t, test_db, s3_store, pub)
    assert (again.status, again.final) == ("awaiting_approval", False)
    assert len(await pending(t, test_db, pub)) == 1
    await decide(t, test_db, pub, "approve")
    done = await attempt(t, test_db, s3_store, pub)
    assert (done.status, done.final) == ("published", True)
    assert len(twin().posts(ref, pub["id"])) == 1
    # Send 2 went out on its second ask (key publication:<id>:2:2).
    assert await executions(test_db, t, pub) == ["1:failed", "2:succeeded"]
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        keys = await s.scalars(
            select(ActionRequest.idempotency_key)
            .where(ActionRequest.target_ref["publication_id"].astext == pub["id"])
            .order_by(ActionRequest.created_at)
        )
        assert [k.removeprefix(f"publication:{pub['id']}:") for k in keys] == ["1", "2", "2:2"]


async def test_a_rejected_first_ask_can_be_asked_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    await ask_approval_for_posts(t, client)
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    await decide(t, test_db, pub, "reject")
    assert (await attempt(t, test_db, s3_store, pub)).status == "held"
    moved = await t.call(
        "marketer",
        "POST",
        f"/publications/{pub['id']}/reschedule",
        {"scheduled_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
    )
    assert moved.status_code == 200, moved.text
    assert (await attempt(t, test_db, s3_store, pub)).status == "awaiting_approval"
    await decide(t, test_db, pub, "approve")
    assert (await attempt(t, test_db, s3_store, pub)).status == "published"
    assert twin().sent(ref, pub["id"]) == 1
