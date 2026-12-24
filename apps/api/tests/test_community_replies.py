"""The brand's replies to comments (backlog 5.6.2, part 1): written by a person, sent only
as ``community.reply`` through the Action Gateway as that person, once, and counted as sent
only when the platform's read returns the reply. A comment a rule sent to a person is never
answered without one."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.community import replies
from mos.community import service as community
from mos.community.models import CommunityComment
from mos.connectors.sdk import CommentDraft
from mos.connectors.simulated.publishing import POST_METRICS
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance.models import Approval
from mos.integrations.models import IntegrationAccount
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_publish_engine import TOKENS, attempt, scheduled, twin

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def commented(
    t: Team, test_db: DbHandles, store: S3ObjectStore, ref: str, *texts: str
) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    """A published post with these comments in the inbox (one stored response)."""
    pub = await scheduled(t, test_db, ref)
    while (done := await attempt(t, test_db, store, pub)).status != "published":
        assert not done.final, done
    (post,) = twin().posts(ref)
    account = pub["integration_account_id"]
    today = str(datetime.now(UTC).date())
    window = {"resource": POST_METRICS, "window_start": today, "window_end": today}
    run = (await t.made("owner", "POST", f"/integrations/{account}/sync", window))["sync_run_id"]
    now = datetime.now(UTC)
    drafts = [
        CommentDraft(f"c-{uuid4().hex[:8]}", post, f"u-{n}", f"Person {n}", text, now)
        for n, text in enumerate(texts)
    ]
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(IntegrationAccount, UUID(account))
        assert row is not None
        await community.ingest(session, system(t), row, UUID(run), drafts)
    r = await t.call("viewer", "GET", "/comments")
    by_text = {c["text"]: c for c in r.json()}
    return pub, post, [by_text[text] for text in texts]


async def send(t: Team, test_db: DbHandles, store: S3ObjectStore, reply_id: str) -> str:
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        done = await replies.attempt(session, ctx, store, TOKENS, UUID(reply_id))
    return done.status


def body(text: str) -> dict[str, str]:
    return {"text": text, "idempotency_key": f"reply-{uuid4()}"}


async def test_a_reply_goes_out_once_verified_and_answers_the_comment(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    _, post, (question,) = await commented(
        t, test_db, s3_store, ref, "Is breakfast included in the package?"
    )
    path = f"/comments/{question['id']}/replies"
    ask = body("Yes, breakfast is included every day.")
    for who in ("viewer", "approver"):
        assert (await t.call(who, "POST", path, ask)).status_code == 403
    queued = await t.made("marketer", "POST", path, ask)
    assert (queued["status"], queued["on_escalated"], queued["attempts"]) == ("queued", False, 0)
    # The same request again is the same reply; the same key for other words is refused.
    again = await t.call("marketer", "POST", path, ask)
    assert (again.status_code, again.json()["id"]) == (200, queued["id"])
    other = await t.call("marketer", "POST", path, {**ask, "text": "No."})
    assert other.json()["code"] == "idempotency_conflict"
    # Nothing reaches the platform before the reply workflow sends it.
    assert twin().replies(ref) == []

    assert await send(t, test_db, s3_store, queued["id"]) == "sent"
    sent = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    assert sent["external_id"] is not None
    assert sent["verified_at"] is not None
    assert sent["url"].startswith(f"https://simulated.invalid/instagram/{post}?comment=")
    (made,) = twin().replies(ref, queued["id"])
    assert twin().reply_text(made) == "Yes, breakfast is included every day."
    # Asked as the person who wrote it, through the gateway.
    r = await t.call("owner", "GET", "/action-requests")
    (request,) = [a for a in r.json() if a["id"] == sent["action_request_id"]]
    assert (request["action_type"], request["decision"]) == ("community.reply", "allow")
    assert (request["requester_type"], request["department"]) == ("user", "community")
    assert request["target_ref"]["comment_id"] == question["id"]
    # Sending again does nothing; the comment is handled by the person who replied.
    assert await send(t, test_db, s3_store, queued["id"]) == "sent"
    assert len(twin().replies(ref)) == 1
    comment = await t.made("viewer", "GET", f"/comments/{question['id']}", None)
    assert comment["status"] == "handled"
    assert comment["decided_by"] == sent["requested_by"]
    listed = (await t.call("viewer", "GET", f"/replies?comment_id={question['id']}")).json()
    assert [r["id"] for r in listed] == [queued["id"]]

    other_org = await team(client, test_db)
    r = await other_org.call("viewer", "GET", f"/replies/{queued['id']}")
    assert r.status_code == 404
    r = await other_org.call("marketer", "POST", path, body("Hello"))
    assert r.status_code == 404


async def test_presses_that_cross_make_one_reply(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bug t2-3: three presses of Send before the page was ready made three replies. With
    the page's key they are one, also when they cross: the press that loses the race to
    save finds the first one's reply and answers with it, not with an error."""
    ref = f"ig-{uuid4().hex[:8]}"
    _, _, (question,) = await commented(t, test_db, s3_store, ref, "Do you open on Sunday?")
    path = f"/comments/{question['id']}/replies"
    ask = body("Yes, from ten to four.")
    presses = await asyncio.gather(*(t.call("marketer", "POST", path, ask) for _ in range(3)))
    assert sorted(r.status_code for r in presses) == [200, 200, 201], [r.text for r in presses]
    assert len({r.json()["id"] for r in presses}) == 1

    # The press that looked before the first saved, and then hit the key's unique index.
    real = replies._by_key
    looked = False

    async def late(session: Any, key: str) -> Any:
        nonlocal looked
        if not looked:
            looked = True
            return None
        return await real(session, key)

    monkeypatch.setattr(replies, "_by_key", late)
    crossed = await t.call("marketer", "POST", path, ask)
    assert (crossed.status_code, crossed.json()["id"]) == (200, presses[0].json()["id"])
    listed = (await t.call("viewer", "GET", f"/replies?comment_id={question['id']}")).json()
    assert len(listed) == 1


async def test_escalated_comments_are_answered_only_by_people(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    _, _, (refund,) = await commented(
        t, test_db, s3_store, ref, "Refund my money or I go to the consumer court"
    )
    assert refund["status"] == "escalated"
    # Nothing but a person can ask for a reply.
    async with tenant_session(system(t), test_db.app_maker) as session:
        with pytest.raises(ProblemError) as refused:
            await replies.request(
                session,
                system(t),
                UUID(t.brand),
                UUID(refund["id"]),
                replies.ReplyIn("We will refund you.", "reply-agent-0001"),
            )
    assert refused.value.code == "person_required"

    answer = "Sorry about this. Our team will call you today."
    queued = await t.made("owner", "POST", f"/comments/{refund['id']}/replies", body(answer))
    assert queued["on_escalated"] is True
    assert await send(t, test_db, s3_store, queued["id"]) == "sent"
    comment = await t.made("viewer", "GET", f"/comments/{refund['id']}", None)
    assert (comment["status"], comment["escalated_because"]) == (
        "handled",
        "escalation_terms@1: refund or compensation (refund)",
    )


async def test_rules_pauses_and_lost_answers(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    # A policy rule can ask for an approval; someone else approves it, then it goes.
    rules = [
        {
            "id": "offers",
            "description": "Replies that offer a discount need approval",
            "scope": {"action_types": ["community.reply"]},
            "when": {"kind": "contains_terms", "terms": ["discount"]},
            "effect": "require_approval",
        }
    ]
    r = await client.put(
        f"/api/v1/orgs/{t.org}/governance/policies",
        json={"rules": rules},
        headers=auth(t.subs["owner"], mfa=True),
    )
    assert r.status_code == 201, r.text
    ref = f"ig-{uuid4().hex[:8]}"
    _, _, (a, b) = await commented(
        t, test_db, s3_store, ref, "Any offers for families?", "Do you fly to Leh?"
    )
    offer = await t.made("marketer", "POST", f"/comments/{a['id']}/replies", body("A discount!"))
    assert await send(t, test_db, s3_store, offer["id"]) == "awaiting_approval"
    assert await send(t, test_db, s3_store, offer["id"]) == "awaiting_approval"
    assert twin().replies(ref) == []
    async with tenant_session(system(t), test_db.app_maker) as session:
        approval = await session.scalar(
            select(Approval)
            .where(Approval.action_request_id.isnot(None))
            .order_by(Approval.created_at.desc())
        )
        assert approval is not None
    decided = await t.call(
        "approver", "POST", f"/approvals/{approval.id}/decision", {"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text
    assert await send(t, test_db, s3_store, offer["id"]) == "sent"

    # The writer withdraws a held reply: it is not sent, and nobody "rejected" it.
    again = await t.made("marketer", "POST", f"/comments/{a['id']}/replies", body("A discount?"))
    assert await send(t, test_db, s3_store, again["id"]) == "awaiting_approval"
    async with tenant_session(system(t), test_db.app_maker) as session:
        held = await session.scalar(
            select(Approval)
            .where(Approval.status == "pending")
            .order_by(Approval.created_at.desc())
        )
        assert held is not None
    withdrew = await t.call(
        "marketer",
        "POST",
        f"/approvals/{held.id}/decision",
        {"decision": "reject", "comment": "wrong offer"},
    )
    assert withdrew.status_code == 200, withdrew.text
    assert await send(t, test_db, s3_store, again["id"]) == "failed"
    reason = (await t.made("viewer", "GET", f"/replies/{again['id']}", None))["reason"]
    assert reason == "Withdrawn by the person who asked, so it was not sent."

    # A pause stops a reply; it fails with the gateway's reason.
    paused = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(t.subs["owner"]),
    )
    assert paused.status_code == 201, paused.text
    stopped = await t.made("marketer", "POST", f"/comments/{b['id']}/replies", body("Yes!"))
    assert await send(t, test_db, s3_store, stopped["id"]) == "failed"
    failed = await t.made("viewer", "GET", f"/replies/{stopped['id']}", None)
    assert "paused" in failed["reason"]
    assert len(twin().replies(ref)) == 1


async def test_an_unknown_outcome_is_read_before_any_retry(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # Every send on this account times out after it arrived.
    ref = f"ig-{uuid4().hex[:8]}:unknown"
    _, _, (comment,) = await commented(t, test_db, s3_store, ref, "Lovely view!")
    queued = await t.made("marketer", "POST", f"/comments/{comment['id']}/replies", body("Thanks!"))
    assert await send(t, test_db, s3_store, queued["id"]) == "unknown"
    reason = (await t.made("viewer", "GET", f"/replies/{queued['id']}", None))["reason"]
    assert reason == "Outcome unknown: simulated timeout after send."
    # The next attempt finds the reply the first one made instead of sending again.
    assert await send(t, test_db, s3_store, queued["id"]) == "sent"
    assert twin().sent(ref, queued["id"]) == 1
    assert len(twin().replies(ref)) == 1


async def test_a_reply_needs_a_connected_account(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub, _, (comment,) = await commented(t, test_db, s3_store, ref, "Hello?")
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(IntegrationAccount, UUID(pub["integration_account_id"]))
        assert row is not None
        row.status = "expired"
    r = await t.call("marketer", "POST", f"/comments/{comment['id']}/replies", body("Hi"))
    assert (r.status_code, r.json()["code"]) == (409, "integration_not_connected")
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert (
            await session.scalar(
                select(CommunityComment.status).where(CommunityComment.id == UUID(comment["id"]))
            )
            == "new"
        )
