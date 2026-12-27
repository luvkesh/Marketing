"""One inbox (Reach idea 6): comments, reviews and community threads that wait for the brand
come back in one queue, most urgent first, with counts over everything waiting. Items leave
it once someone decides about them in their own module; another organization sees nothing."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.connectors.simulated.publishing import POST_COMMENTS
from mos.connectors.simulated.reviews import twins
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.inbox.service import KINDS, URGENCIES
from mos.orchestration.relay import waiting_on_approval
from mos.orchestration.types import REPLY_CHANGED
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_community import published
from tests.test_community_drafts import ANSWER
from tests.test_community_external import found
from tests.test_community_replies import body, commented, send
from tests.test_reviews import synced

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def inbox(t: Team, query: str = "") -> dict[str, Any]:
    return await t.made("viewer", "GET", f"/inbox{query}", None)


def app_with_reviews() -> str:
    """A practice app with two or more unanswered reviews in the last week. What an app gets
    depends on its name and the day: a random one has fewer than two about once in 200."""
    play = next(x for x in twins() if x.profile.platform == "simulated_google_play")
    today = datetime.now(UTC).date()
    while True:
        ref = f"com.example.{uuid4().hex[:6]}"
        week = [r for n in range(7) for r in play.reviews_on(ref, today - timedelta(days=n))]
        if sum(bool(r.text.strip()) and r.reply_text is None for r in week) >= 2:
            return ref


async def everything(t: Team, test_db: DbHandles, store: S3ObjectStore) -> None:
    """Comments on a post, Google Play reviews and threads in a watched community."""
    pub, _ = await published(t, test_db, store)
    today = datetime.now(UTC).date()
    window = {
        "resource": POST_COMMENTS,
        "window_start": str(today - timedelta(days=10)),
        "window_end": str(today),
    }
    await t.made("owner", "POST", f"/integrations/{pub['integration_account_id']}/sync", window)
    await synced(t, "simulated_google_play", app_with_reviews())
    await found(t)


async def test_comments_reviews_and_threads_wait_in_one_queue(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    empty = await inbox(t)
    assert empty["items"] == []
    assert empty["counts"]["all"] == 0
    assert empty["more"] is False

    await everything(t, test_db, s3_store)
    out = await inbox(t)
    items = out["items"]
    kinds = {i["kind"] for i in items}
    assert {"comment", "review", "thread"} <= kinds
    comments = (await t.call("viewer", "GET", "/comments?status=new")).json()
    escalated = (await t.call("viewer", "GET", "/comments?status=escalated")).json()
    assert out["counts"]["comment"] == len(comments) + len(escalated)
    assert out["counts"]["all"] == len(items)
    assert sum(out["counts"][u] for u in URGENCIES) == len(items)
    # Most urgent first, then newest within one urgency.
    ranks = [URGENCIES.index(i["urgency"]) for i in items]
    assert ranks == sorted(ranks)
    for a, b in pairwise(items):
        if a["urgency"] == b["urgency"]:
            assert a["at"] >= b["at"]
    for i in items:
        assert i["data_realm"] == "demo"
        if i["kind"] == "review":
            assert 1 <= i["rating"] <= 5
        if i["kind"] == "thread":
            assert i["url"].startswith("https://")
        if i["urgency"] == "needs_person" and i["kind"] in ("comment", "review"):
            assert i["why"]

    # A filter narrows the list but not the counts.
    reviews = await inbox(t, "?kind=review")
    assert {i["kind"] for i in reviews["items"]} == {"review"}
    assert len(reviews["items"]) == out["counts"]["review"]
    assert reviews["counts"] == out["counts"]
    # Each kind and urgency pair counts what both filters together show.
    for k in KINDS:
        assert sum(out["counts"][f"{k}:{u}"] for u in URGENCIES) == out["counts"][k]
        for u in URGENCIES:
            both = await inbox(t, f"?kind={k}&urgency={u}")
            assert len(both["items"]) == out["counts"][f"{k}:{u}"]
    first = await inbox(t, "?limit=1")
    assert len(first["items"]) == 1
    assert first["more"] is True
    r = await t.call("viewer", "GET", "/inbox?kind=email")
    assert r.status_code == 422


async def test_an_item_leaves_once_someone_decides_about_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await everything(t, test_db, s3_store)
    before = await inbox(t)
    by_kind = {i["kind"]: i for i in reversed(before["items"])}
    review, thread, comment = by_kind["review"], by_kind["thread"], by_kind["comment"]
    body = {"status": "dismissed"}
    await t.made("marketer", "POST", f"/reviews/{review['id']}/decision", body)
    await t.made("marketer", "POST", f"/community-threads/{thread['id']}/status", body)
    await t.made("marketer", "POST", f"/comments/{comment['id']}/decision", body)
    after = await inbox(t)
    left = {i["id"] for i in after["items"]}
    assert not {review["id"], thread["id"], comment["id"]} & left
    assert after["counts"]["all"] == before["counts"]["all"] - 3

    # A reply on its way shows on the item while it stays in the queue.
    waiting = next(i for i in after["items"] if i["kind"] == "review")
    ask = {"text": "Thank you for writing to us.", "idempotency_key": f"rr-{uuid4()}"}
    await t.made("marketer", "POST", f"/reviews/{waiting['id']}/replies", ask)
    again = {i["id"]: i for i in (await inbox(t))["items"]}
    assert again[waiting["id"]]["progress"] == "replying"


async def test_needs_a_person_follows_the_comment_status(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    _, _, (legal,) = await commented(
        t, test_db, s3_store, ref, "Refund my money or I go to consumer court"
    )
    first = {i["id"]: i for i in (await inbox(t))["items"]}
    assert first[legal["id"]]["urgency"] == "needs_person"
    # A person moves it back to new: the category still says escalate, but no one is needed.
    await t.made("marketer", "POST", f"/comments/{legal['id']}/decision", {"status": "new"})
    out = await inbox(t)
    after = {i["id"]: i for i in out["items"]}
    assert after[legal["id"]]["urgency"] != "needs_person"
    waiting = await t.made("viewer", "GET", "/comments/waiting", None)
    assert out["counts"]["comment:needs_person"] == waiting["escalated"]


async def test_a_comment_a_person_sends_to_a_person_says_so(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    _, _, (plain,) = await commented(t, test_db, s3_store, ref, "Follow back for follow back")
    await t.made("marketer", "POST", f"/comments/{plain['id']}/decision", {"status": "escalated"})
    items = {i["id"]: i for i in (await inbox(t))["items"]}
    assert items[plain["id"]]["urgency"] == "needs_person"
    assert items[plain["id"]]["why"] == "A teammate sent it to a person."


async def test_a_reply_that_was_not_sent_shows_on_the_item(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    _, _, (question,) = await commented(t, test_db, s3_store, ref, "Do you fly to Leh?")
    paused = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(t.subs["owner"]),
    )
    assert paused.status_code == 201, paused.text
    reply = await t.made("marketer", "POST", f"/comments/{question['id']}/replies", body("Yes!"))
    on_way = {i["id"]: i for i in (await inbox(t))["items"]}
    assert on_way[question["id"]]["progress"] == "replying"
    assert await send(t, test_db, s3_store, reply["id"]) == "failed"
    after = {i["id"]: i for i in (await inbox(t))["items"]}
    assert after[question["id"]]["progress"] == "failed"


async def test_a_held_reply_waits_for_approval_and_an_answered_comment_says_so(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    rules = [
        {
            "id": "refunds",
            "description": "Replies about refunds need approval",
            "scope": {"action_types": ["community.reply"]},
            "when": {"kind": "contains_terms", "terms": ["money back"]},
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
    _, _, (question,) = await commented(t, test_db, s3_store, ref, "Do you fly to Leh?")
    held = await t.made(
        "marketer", "POST", f"/comments/{question['id']}/replies", body("Yes, or money back.")
    )
    assert await send(t, test_db, s3_store, held["id"]) == "awaiting_approval"
    # Waiting for a person's yes is not "on its way".
    items = {i["id"]: i for i in (await inbox(t))["items"]}
    assert items[question["id"]]["progress"] == "approval"

    # Approved and sent, then put back to new: the item says it was answered already.
    pending = await t.call("approver", "GET", "/approvals?status=pending", None)
    assert pending.status_code == 200, pending.text
    (waiting,) = pending.json()
    decided = await t.call(
        "approver", "POST", f"/approvals/{waiting['id']}/decision", {"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text
    # The decision tells the reply's workflow to read it now, not at its next poll.
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        told = await s.scalar(
            select(OutboxEvent).where(OutboxEvent.event_type == "governance.approval.decided")
        )
    assert told is not None
    assert waiting_on_approval(told) == (f"reply:{held['id']}", REPLY_CHANGED)
    assert await send(t, test_db, s3_store, held["id"]) == "sent"
    await t.made("marketer", "POST", f"/comments/{question['id']}/decision", {"status": "new"})
    items = {i["id"]: i for i in (await inbox(t))["items"]}
    assert items[question["id"]]["progress"] == "answered"
    assert items[question["id"]]["answered_at"] is not None


async def test_a_draft_that_failed_the_checks_waits_for_no_one(t: Team) -> None:
    await found(t)
    thread = (await inbox(t, "?kind=thread"))["items"][0]
    path = f"/community-threads/{thread['id']}/drafts"
    bare = await t.made("marketer", "POST", path, {"text": ANSWER})
    assert bare["qa_passed"] is False
    items = {i["id"]: i for i in (await inbox(t, "?kind=thread"))["items"]}
    assert items[thread["id"]]["progress"] == "none"


async def test_another_organization_sees_nothing(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, t: Team
) -> None:
    await everything(t, test_db, s3_store)
    assert (await inbox(t))["counts"]["all"] > 0
    other = await team(client, test_db)
    out = await inbox(other)
    assert out["items"] == []
    assert out["counts"]["all"] == 0
    # Someone of the other organization asking for this brand's inbox gets nothing.
    r = await t.client.get(f"{t.base}/inbox", headers=auth(other.subs["owner"]))
    assert r.status_code in (403, 404)


async def test_counts_are_totals_and_the_most_urgent_are_read_first(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Speed hunt 3: each source is read a few hundred rows at a time. The counts are totals
    of everything waiting, and the rows read are the most urgent, not the newest."""
    await everything(t, test_db, s3_store)
    full = await inbox(t)
    comments = [i for i in full["items"] if i["kind"] == "comment"]
    assert len(comments) >= 2
    monkeypatch.setattr("mos.inbox.service.PER_SOURCE", 1)
    few = await inbox(t)
    assert few["counts"] == full["counts"]
    assert few["more"] is True
    # The one comment read is the most urgent of them all, whatever its age.
    (read,) = [i for i in few["items"] if i["kind"] == "comment"]
    assert read["id"] == comments[0]["id"]
    # A narrowed list is read from every waiting row, not from the rows read unnarrowed.
    for u in URGENCIES:
        if full["counts"][f"comment:{u}"]:
            narrowed = await inbox(t, f"?kind=comment&urgency={u}")
            assert [i["id"] for i in narrowed["items"]] == [
                next(i["id"] for i in comments if i["urgency"] == u)
            ]
