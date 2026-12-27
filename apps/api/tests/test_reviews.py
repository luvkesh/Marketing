"""Reviews and reputation (growth backlog EG.2): reviews come in by a connected account's
sync, kept once, flagged in code; numbers per channel are computed from them (none is
unavailable, never zero); a reply goes out only as ``community.review_reply`` through the Action
Gateway as the person who wrote it, once, verified; another organization sees nothing."""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import aliased

from mos.audit.models import AuditEvent
from mos.connectors import registry
from mos.connectors.sdk import ReviewRead
from mos.connectors.simulated import reviews as simulated_reviews
from mos.core.db import OrgContext, stepped_session, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations.models import IntegrationAccount
from mos.measurement import reviews as reviews_totals
from mos.measurement.models import MetricObservation
from mos.reputation import replies
from mos.reputation import service as reputation
from mos.reputation.models import Review
from mos.reputation.service import flags
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS
from tests.test_sends_survive_worker_stop import worker_stops_after_send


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


async def rating(t: Team, days: int = 30, channel: str | None = None) -> dict[str, Any]:
    """ "Average review rating" as Results works it out."""
    today = datetime.now(UTC).date()
    out = await t.made(
        "marketer",
        "POST",
        "/measurement/calculations",
        {
            "kpi": "review_rating",
            "period_start": str(today - timedelta(days=days)),
            "period_end": str(today),
            "realm": "demo",
            "channel": channel,
        },
    )
    return out


@pytest.mark.integration
async def test_results_show_the_average_rating_of_the_reviews(t: Team, test_db: DbHandles) -> None:
    assert (await rating(t))["status"] == "unavailable"
    await synced(t, "simulated_google_business", "loc-1")
    await synced(t, "simulated_google_business", "loc-2")
    await synced(t, "simulated_app_store", "123456789")
    listed = (await t.call("viewer", "GET", "/reviews")).json()

    def expected(rows: list[dict[str, Any]]) -> tuple[str, str]:
        points = sum(r["rating"] for r in rows)
        return f"{Decimal(points) / len(rows):.2f}", str(len(rows))

    shown = await rating(t)
    assert (shown["status"], shown["classification"]) == ("ok", "calculated")
    assert (shown["value"], shown["inputs"]["review_count"]) == expected(listed)
    # Two locations on one channel add up, weighted by their reviews.
    google = [r for r in listed if r["channel"] == "google_business"]
    shown = await rating(t, channel="google_business")
    assert (shown["value"], shown["inputs"]["review_count"]) == expected(google)
    # Demo reviews never reach the live number.
    today = datetime.now(UTC).date()
    live = await t.made(
        "marketer",
        "POST",
        "/measurement/calculations",
        {"kpi": "review_rating", "period_start": str(today), "period_end": str(today)},
    )
    assert live["status"] == "unavailable"


@pytest.mark.integration
async def test_a_days_stars_follow_the_reviews_kept(t: Team, test_db: DbHandles) -> None:
    account, out = await synced(t, "simulated_app_store", "987654321", days=5)
    org, brand = UUID(t.org), UUID(t.brand)
    ctx = OrgContext(org, "system", None)
    day, before, after = date(2026, 11, 20), date(2026, 11, 19), date(2026, 11, 21)

    def review(
        ref: str, stars: int, on: date, text: str = "Words", at: time = time(17, 0)
    ) -> ReviewRead:
        # 17:00 UTC is 22:30 the same day in Asia/Kolkata, the brand's zone.
        when = datetime.combine(on, at, tzinfo=UTC)
        return ReviewRead(ref, stars, text, "Asha", when, None, None, "en")

    async def take(*reviews: ReviewRead) -> None:
        async with tenant_session(ctx, test_db.app_maker) as session:
            row = await session.get(IntegrationAccount, UUID(account))
            assert row is not None
            await reputation.ingest(session, ctx, row, UUID(out["sync_run_id"]), reviews)

    async def totals() -> dict[tuple[date, str], int]:
        """The rows in force: those no later row supersedes."""
        async with tenant_session(ctx, test_db.app_maker) as session:
            newer = aliased(MetricObservation)
            rows = await session.scalars(
                select(MetricObservation).where(
                    MetricObservation.brand_id == brand,
                    MetricObservation.period_start.in_([day, before, after]),
                    ~exists().where(newer.supersedes_id == MetricObservation.id),
                )
            )
            found = {(o.period_start, o.metric_key): int(o.value or 0) for o in rows}
        return found

    await take(review("a", 5, day), review("b", 2, day))
    assert await totals() == {(day, "review_count"): 2, (day, "rating_points"): 7}
    # The platform returns only one of the day's reviews, unchanged: the day keeps both.
    await take(review("a", 5, day))
    assert await totals() == {(day, "review_count"): 2, (day, "rating_points"): 7}
    # One is edited to other stars, a new one arrives: the day is corrected, not doubled.
    await take(review("b", 4, day), review("c", 1, day))
    assert await totals() == {(day, "review_count"): 3, (day, "rating_points"): 10}
    # A review edited on another day, as the platform dates it, leaves its old day.
    await take(review("c", 1, before, "Other words"))
    assert await totals() == {
        (day, "review_count"): 2,
        (day, "rating_points"): 9,
        (before, "review_count"): 1,
        (before, "rating_points"): 1,
    }
    # t3-4: written at 20:00 UTC on the 20th, 01:30 on the 21st in India: the 21st's.
    await take(review("d", 3, day, at=time(20, 0)))
    assert await totals() == {
        (day, "review_count"): 2,
        (day, "rating_points"): 9,
        (before, "review_count"): 1,
        (before, "rating_points"): 1,
        (after, "review_count"): 1,
        (after, "rating_points"): 3,
    }
    # The last days are India's days too.
    async with tenant_session(ctx, test_db.app_maker) as session:
        found = await reputation.numbers(session, brand, days=1, today=after)
    assert [(n.channel, n.reviews, n.average_rating) for n in found] == [("app_store", 1, 3.0)]


@pytest.mark.integration
async def test_reviews_kept_before_their_stars_were_counted_are_counted_once(
    t: Team, test_db: DbHandles
) -> None:
    account, out = await synced(t, "simulated_app_store", "555", days=40)
    ctx = OrgContext(UUID(t.org), "system", None)
    # As an account synced before this was built: its reviews, and no totals. A record of
    # measurement is never deleted, so the reviews move to an account of their own.
    other = await connect(t, "simulated_app_store", "556")
    async with tenant_session(ctx, test_db.app_maker) as session:
        old = await session.scalar(
            select(func.min(Review.reviewed_at)).where(
                Review.integration_account_id == UUID(account)
            )
        )
        await session.execute(
            update(Review)
            .where(Review.integration_account_id == UUID(account))
            .values(integration_account_id=UUID(other["id"]))
        )
        assert old is not None
        first = await reviews_totals.begin(session, UUID(other["id"]), UUID(out["sync_run_id"]))
        assert first[1] is True
    today = datetime.now(UTC).date()
    window = {"resource": "reviews", "window_start": str(today - timedelta(days=3)),
              "window_end": str(today)}  # fmt: skip
    await t.made("owner", "POST", f"/integrations/{other['id']}/sync", window)
    async with tenant_session(ctx, test_db.app_maker) as session:
        days = {
            o.period_start: int(o.value or 0)
            for o in await session.scalars(
                select(MetricObservation).where(
                    MetricObservation.entity_id == other["id"],
                    MetricObservation.metric_key == "review_count",
                )
            )
        }
        kept = Counter(
            at.astimezone(UTC).date()
            for at in await session.scalars(
                select(Review.reviewed_at).where(Review.integration_account_id == UUID(other["id"]))
            )
        )
    assert days == dict(kept)
    assert min(days) == old.astimezone(UTC).date()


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
    assert r.json()["title"] == "Google Play takes a reply of at most 350 characters"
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
async def test_a_reply_begun_by_a_stopped_worker_is_held_for_a_person_not_sent_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t5-02: the store took the reply, then the worker was stopped before the answer was
    committed. A store's reviews can't be read for what a send made, so the retry holds it
    as outcome unknown for a person to check, and sends nothing."""
    await synced(t, "simulated_google_play", "com.example.stopped")
    review = (await t.call("viewer", "GET", "/reviews?flag=needs_reply")).json()[0]
    ask = {"text": "Thank you for writing to us.", "idempotency_key": f"rr-{uuid4()}"}
    queued = await t.made("marketer", "POST", f"/reviews/{review['id']}/replies", ask)
    ctx = OrgContext(UUID(t.org), "system", None)

    async def stepped() -> replies.Attempt:
        async with stepped_session(ctx, test_db.app_maker) as session:
            return await replies.attempt(
                session, ctx, s3_store, TOKENS, UUID(queued["id"]), steps=True
            )

    with (
        worker_stops_after_send(registry.connectors()["simulated_google_play"]) as took,
        pytest.raises(asyncio.CancelledError),
    ):
        await stepped()
    assert took == ["community.review_reply"]
    with worker_stops_after_send(registry.connectors()["simulated_google_play"]) as again:
        held = await stepped()
        assert (held.status, held.final) == ("unknown", True)
        # Held: another attempt sends nothing either.
        assert (await stepped()).final
    assert again == []
    shown = (await t.call("viewer", "GET", f"/review-replies/{queued['id']}")).json()
    assert shown["status"] == "unknown"
    assert shown["reason"].startswith("Outcome unknown: the worker stopped")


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


@pytest.mark.integration
async def test_the_next_sync_keeps_a_reply_the_brand_sent(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t3-1: a read that shows no reply does not erase one the brand sent and the platform
    verified; a reply really gone on the platform puts the review back to waiting."""
    account, out = await synced(t, "simulated_app_store", "555000111", days=10)
    waiting = (await t.call("viewer", "GET", "/reviews?flag=needs_reply")).json()
    review = waiting[0]
    words = "Sorry Manoj ji, we will refund. 🙏 माफ़ कीजिए"
    ask = {"text": words, "idempotency_key": f"rr-{uuid4()}"}
    queued = await t.made("marketer", "POST", f"/reviews/{review['id']}/replies", ask)
    assert await send(t, test_db, s3_store, queued["id"]) == "sent"
    today = datetime.now(UTC).date()
    window = {"resource": "reviews", "window_start": str(today - timedelta(days=10)),
              "window_end": str(today)}  # fmt: skip

    async def resync_and_get() -> dict[str, Any]:
        r = await t.call("owner", "POST", f"/integrations/{account}/sync", window)
        assert r.status_code in (200, 201), r.text
        return dict((await t.call("viewer", "GET", f"/reviews/{review['id']}")).json())

    # The twin shows the reply it was sent.
    after = await resync_and_get()
    assert (after["status"], after["reply_text"]) == ("replied", ask["text"])
    assert "needs_reply" not in after["flags"]
    # A read from somewhere that does not hold it yet (another worker) keeps it too.
    twin = registry.get("simulated_app_store")
    assert isinstance(twin, simulated_reviews.SimulatedReviews)
    twin._sent.clear()
    after = await resync_and_get()
    assert (after["status"], after["reply_text"]) == ("replied", ask["text"])
    assert after["replied_at"]
    assert "needs_reply" not in after["flags"]
    still = (await t.call("viewer", "GET", "/reviews?flag=needs_reply")).json()
    assert review["id"] not in {r["id"] for r in still}

    # A reply the platform showed that is gone: the review waits for a reply again.
    theirs = next(
        r
        for r in (await t.call("viewer", "GET", "/reviews")).json()
        if r["reply_text"] and r["status"] == "replied" and r["id"] != review["id"]
    )
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(IntegrationAccount, UUID(account))
        kept = await session.get(Review, UUID(theirs["id"]))
        assert row is not None
        assert kept is not None
        read = ReviewRead(kept.platform_review_id, kept.rating, kept.text, kept.author_name,
                          kept.reviewed_at, None, None, "en")  # fmt: skip
        await reputation.ingest(session, ctx, row, UUID(out["sync_run_id"]), [read])
    gone = (await t.call("viewer", "GET", f"/reviews/{theirs['id']}")).json()
    assert (gone["status"], gone["reply_text"]) == ("new", None)
    assert "needs_reply" in gone["flags"]


@pytest.mark.integration
async def test_older_reviews_come_page_by_page(t: Team) -> None:
    """t3-3: past the first page, older reviews can still be reached."""
    await synced(t, "simulated_app_store", "777000222", days=40)
    everything = (await t.call("viewer", "GET", "/reviews?limit=500")).json()
    assert len(everything) > 10
    seen: list[str] = []
    query = "/reviews?limit=7"
    while True:
        page = (await t.call("viewer", "GET", query)).json()
        seen += [r["id"] for r in page]
        if len(page) < 7:
            break
        last = page[-1]
        at = last["reviewed_at"].replace("+", "%2B")
        query = f"/reviews?limit=7&before_at={at}&before_id={last['id']}"
    assert seen == [r["id"] for r in everything]
    half = await t.call("viewer", "GET", f"/reviews?before_id={everything[0]['id']}")
    assert half.status_code == 422
