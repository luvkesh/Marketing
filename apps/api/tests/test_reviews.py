"""Reviews and reputation (growth backlog EG.2): reviews come in by a connected account's
sync, kept once, flagged in code; numbers per channel are computed from them (none is
unavailable, never zero); a reply goes out only as ``community.review_reply`` through the Action
Gateway as the person who wrote it, once, verified; another organization sees nothing."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.reputation import replies
from mos.reputation.service import flags
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def test_flags_are_set_in_code() -> None:
    assert flags(1, "", replied=False) == ["complaint"]
    assert flags(5, "Lovely, but I want a refund for the extra night", replied=False) == [
        "urgent",
        "needs_reply",
    ]
    assert flags(4, "Worst app ever", replied=True) == ["complaint"]
    assert flags(5, "Great!", replied=False) == ["needs_reply"]
    assert flags(3, "I will go to consumer court", replied=False) == [
        "urgent",
        "needs_reply",
    ]


async def synced(t: Team, platform: str, ref: str, days: int = 30) -> tuple[str, dict[str, Any]]:
    account = await connect(t, platform, ref)
    today = datetime.now(UTC).date()
    window = {
        "resource": "reviews",
        "window_start": str(today - timedelta(days=days)),
        "window_end": str(today),
    }
    out = await t.made("owner", "POST", f"/integrations/{account['id']}/sync", window)
    return str(account["id"]), out


async def send(t: Team, test_db: DbHandles, store: S3ObjectStore, reply_id: str) -> str:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        done = await replies.attempt(session, ctx, store, TOKENS, UUID(reply_id))
    return done.status


@pytest.mark.integration
async def test_reviews_come_in_once_with_their_flags(t: Team) -> None:
    play, out = await synced(t, "simulated_google_play", "com.example.app")
    assert out["written"] == 0  # reviews are not numbers
    listed = (await t.call("viewer", "GET", "/reviews")).json()
    assert len(listed) == out["reviews_new"] > 0
    oldest = min(datetime.fromisoformat(r["reviewed_at"]) for r in listed)
    # Google Play returns only the last 7 days, whatever window was asked for.
    assert oldest.date() >= datetime.now(UTC).date() - timedelta(days=7)
    for r in listed:
        assert r["channel"] == "google_play"
        assert r["data_realm"] == "demo"
        assert ("complaint" in r["flags"]) == (
            r["rating"] <= 2 or any(w in r["text"].lower() for w in ("worst", "terrible"))
        )
    # The same reviews read again are kept once.
    _, again = await synced(t, "simulated_google_business", "loc-1")
    today = datetime.now(UTC).date()
    window = {"resource": "reviews", "window_start": str(today - timedelta(days=30)),
              "window_end": str(today)}  # fmt: skip
    r = await t.call("owner", "POST", f"/integrations/{play}/sync", window)
    assert r.json()["reviews_new"] == 0
    total = (await t.call("viewer", "GET", "/reviews")).json()
    assert len(total) == len(listed) + again["reviews_new"]
    complaints = (await t.call("viewer", "GET", "/reviews?flag=complaint")).json()
    assert all("complaint" in c["flags"] for c in complaints)

    numbers = {n["channel"]: n for n in (await t.call("viewer", "GET", "/reviews/numbers")).json()}
    avg = numbers["google_play"]["average_rating"]
    assert avg["status"] == "ok"
    assert avg["classification"] == "calculated"
    ratings = [r["rating"] for r in listed]
    assert float(avg["value"]) == round(sum(ratings) / len(ratings), 2)


@pytest.mark.integration
async def test_a_reply_goes_out_through_the_gateway_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await synced(t, "simulated_google_play", "com.example.reply")
    listed = (await t.call("viewer", "GET", "/reviews?flag=needs_reply")).json()
    review = listed[0]
    path = f"/reviews/{review['id']}/replies"
    ask = {"text": "Thank you for writing to us.", "idempotency_key": f"rr-{uuid4()}"}
    assert (await t.call("viewer", "POST", path, ask)).status_code == 403
    long = {**ask, "text": "x" * 351, "idempotency_key": f"rr-{uuid4()}"}
    r = await t.call("marketer", "POST", path, long)
    assert (r.status_code, r.json()["code"]) == (422, "reply_too_long")  # Google Play: 350
    queued = await t.made("marketer", "POST", path, ask)
    assert (queued["status"], queued["attempts"]) == ("queued", 0)
    assert queued["routine"] == (review["rating"] >= 4 and "complaint" not in review["flags"]
                                 and "urgent" not in review["flags"])  # fmt: skip
    again = await t.call("marketer", "POST", path, ask)
    assert (again.status_code, again.json()["id"]) == (200, queued["id"])
    busy = await t.call("marketer", "POST", path, {**ask, "idempotency_key": f"rr-{uuid4()}"})
    assert busy.json()["code"] == "reply_in_progress"

    assert await send(t, test_db, s3_store, queued["id"]) == "sent"
    sent = (await t.call("viewer", "GET", f"/review-replies/{queued['id']}")).json()
    assert sent["external_id"]
    assert sent["verified_at"]
    after = (await t.call("viewer", "GET", f"/reviews/{review['id']}")).json()
    assert (after["status"], after["reply_text"]) == ("replied", ask["text"])
    assert "needs_reply" not in after["flags"]
    # Sending again changes nothing: it was sent once.
    assert await send(t, test_db, s3_store, queued["id"]) == "sent"

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        asked = list(
            await session.scalars(
                select(ActionRequest).where(ActionRequest.action_type == "community.review_reply")
            )
        )
        events = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("reviews.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert len(asked) == 1
    assert asked[0].decision == "allow"
    assert asked[0].payload["review_ref"]
    assert events[0] == "reviews.ingested"
    assert "reviews.reply.requested" in events
    assert events[-1] == "reviews.reply.sent"

    r = await t.call(
        "marketer", "POST", f"/reviews/{review['id']}/decision", {"status": "dismissed"}
    )
    assert (r.status_code, r.json()["code"]) == (409, "already_replied")


@pytest.mark.integration
async def test_another_organization_sees_no_review(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    await synced(t, "simulated_app_store", "123456789")
    # One the brand has not replied to (the twin replies to some five-star reviews).
    review = next(
        r
        for r in (await t.call("viewer", "GET", "/reviews")).json()
        if r["reply_text"] is None and "needs_reply" in r["flags"]
    )
    dismissed = await t.made(
        "marketer", "POST", f"/reviews/{review['id']}/decision", {"status": "dismissed"}
    )
    assert dismissed["status"] == "dismissed"
    # Set aside, it needs nothing: it leaves the "waiting for a reply" list.
    waiting = (await t.call("viewer", "GET", "/reviews?flag=needs_reply")).json()
    assert review["id"] not in {r["id"] for r in waiting}
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/reviews")).json() == []
    assert (await other.call("viewer", "GET", "/reviews/numbers")).json() == []
    assert (await other.call("viewer", "GET", f"/reviews/{review['id']}")).status_code == 404
    r = await other.call(
        "marketer",
        "POST",
        f"/reviews/{review['id']}/replies",
        {"text": "hi", "idempotency_key": f"rr-{uuid4()}"},
    )
    assert r.status_code == 404
