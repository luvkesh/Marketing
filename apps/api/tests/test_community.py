"""The community inbox (backlog 5.6.1, part 1): comments on the brand's verified posts are
read by the account's sync (read-only), kept once, tied to the publication and to the stored
platform response, escalated by a rule when they name an always-human topic, and decided by
people. Nothing is replied to."""

import hashlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from mos.audit.models import AuditEvent
from mos.community import service as community
from mos.community.escalation import escalation
from mos.connectors.sdk import CommentDraft
from mos.connectors.simulated.publishing import POST_COMMENTS, POST_METRICS
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import SyncRun
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_publish_engine import attempt, scheduled, twin

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def comments(t: Team, query: str = "") -> list[dict[str, Any]]:
    r = await t.call("viewer", "GET", f"/comments{query}")
    assert r.status_code == 200, r.text
    rows: list[dict[str, Any]] = r.json()
    return rows


async def published(
    t: Team, test_db: DbHandles, store: S3ObjectStore, days: int = 10
) -> tuple[dict[str, Any], str]:
    """A verified Instagram post that went out ``days`` ago, and its platform id."""
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    assert (await attempt(t, test_db, store, pub)).status == "published"
    (post,) = twin().posts(ref)
    twin().backdate(post, days)
    return pub, post


async def test_comments_on_a_post_come_into_the_inbox_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    pub, post = await published(t, test_db, s3_store)
    account = pub["integration_account_id"]
    today = datetime.now(UTC).date()
    window = {
        "resource": POST_COMMENTS,
        "window_start": str(today - timedelta(days=10)),
        "window_end": str(today),
    }
    synced = await t.made("owner", "POST", f"/integrations/{account}/sync", window)
    assert synced["written"] == 0  # comments are not numbers
    assert synced["comments_new"] > 0

    listed = await comments(t)
    assert len(listed) == synced["comments_new"]
    assert {c["publication_id"] for c in listed} == {pub["id"]}
    assert {c["post_ref"] for c in listed} == {post}
    assert {c["sync_run_id"] for c in listed} == {synced["sync_run_id"]}
    assert {c["data_realm"] for c in listed} == {"demo"}

    # Each comment is in the stored platform response, word for word.
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        run = await session.scalar(select(SyncRun).where(SyncRun.id == UUID(synced["sync_run_id"])))
        assert run is not None
        assert run.raw_storage_key is not None
        raw = await s3_store.read(run.raw_storage_key, 1_000_000)
    assert hashlib.sha256(raw).hexdigest() == synced["raw_sha256"]
    stored = {c["id"]: c for c in json.loads(raw)["comments"]}
    for c in listed:
        assert stored[c["platform_comment_id"]]["text"] == c["text"]

    # Comments that name an always-human topic were escalated by the rule as they arrived;
    # the rest wait, uncategorized, for a person (the classifying agent is part 2).
    for c in listed:
        if escalation(c["text"]) is None:
            assert (c["status"], c["category"], c["categorized_by"]) == ("new", None, None)
        else:
            assert (c["status"], c["category"], c["categorized_by"]) == (
                "escalated",
                "escalate",
                "rule",
            )
            assert c["escalated_because"].startswith("escalation_terms@1: ")
    # Escalated first, then new; newest first within each.
    ranks = [0 if c["status"] == "escalated" else 1 for c in listed]
    assert ranks == sorted(ranks)
    waiting = await t.made("viewer", "GET", "/comments/waiting", None)
    assert waiting["new"] + waiting["escalated"] == len(listed)
    assert waiting["escalated"] == sum(1 for c in listed if c["status"] == "escalated")

    # Read again: the same comments stay one row each.
    again = await t.call("owner", "POST", f"/integrations/{account}/sync", window)
    assert (again.status_code, again.json()["comments_new"]) == (200, 0)
    assert len(await comments(t)) == len(listed)
    # A post's comments can be listed on their own.
    mine = await comments(t, f"?publication_id={pub['id']}")
    assert len(mine) == len(listed)


async def test_people_decide_and_the_rule_stays_on_record(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    pub, post = await published(t, test_db, s3_store, days=0)
    ctx = OrgContext(UUID(t.org), "system", None)
    now = datetime.now(UTC)
    drafts = [
        CommentDraft("c-1", post, "u-1", "Asha R", "Is breakfast included?", now),
        CommentDraft(
            "c-2", post, "u-2", "Vikram S", "Refund my money or I go to consumer court", now
        ),
        CommentDraft("c-3", "not-ours", "u-3", "Neha P", "Follow back for follow back", now),
    ]
    # The comments below stand for what one stored platform response held (a numbers sync
    # here, so the twin adds no comments of its own).
    today = str(now.date())
    window = {"resource": POST_METRICS, "window_start": today, "window_end": today}
    synced = await t.made(
        "owner", "POST", f"/integrations/{pub['integration_account_id']}/sync", window
    )
    run = UUID(synced["sync_run_id"])
    async with tenant_session(ctx, test_db.app_maker) as session:
        account = await session.get(IntegrationAccount, UUID(pub["integration_account_id"]))
        assert account is not None
        first = await community.ingest(session, ctx, account, run, drafts)
        replay = await community.ingest(session, ctx, account, run, drafts)
    assert (first.new, first.known, first.escalated) == (3, 0, 1)
    assert (replay.new, replay.known, replay.escalated) == (0, 3, 0)

    listed = await comments(t)
    by_id = {c["platform_comment_id"]: c for c in listed}
    assert next(c["platform_comment_id"] for c in listed) == "c-2"
    assert by_id["c-2"]["escalated_because"] == (
        "escalation_terms@1: refund or compensation (refund)"
    )
    # A comment on a post we did not publish still belongs to the account.
    assert by_id["c-3"]["publication_id"] is None
    assert by_id["c-1"]["publication_id"] == pub["id"]

    spam = by_id["c-3"]["id"]
    decision = {"status": "dismissed", "category": "spam", "note": "spam"}
    for who in ("viewer", "approver"):
        r = await t.call(who, "POST", f"/comments/{spam}/decision", decision)
        assert r.status_code == 403
    done = await t.made("marketer", "POST", f"/comments/{spam}/decision", decision)
    assert (done["status"], done["category"], done["categorized_by"]) == (
        "dismissed",
        "spam",
        "person",
    )
    assert done["decided_by"] is not None
    assert done["decided_at"] is not None

    # A person handles the escalated one; the rule's reason stays.
    legal = by_id["c-2"]["id"]
    handled = await t.made(
        "owner", "POST", f"/comments/{legal}/decision", {"status": "handled", "note": "Called"}
    )
    assert (handled["status"], handled["category"], handled["categorized_by"]) == (
        "handled",
        "escalate",
        "rule",
    )
    assert handled["escalated_because"] == by_id["c-2"]["escalated_because"]
    assert handled["note"] == "Called"
    # Sending the same category back (the form's current value) keeps the rule's name on it.
    again = {"status": "handled", "category": "escalate"}
    same = await t.made("owner", "POST", f"/comments/{legal}/decision", again)
    assert (same["category"], same["categorized_by"]) == ("escalate", "rule")

    bad = await t.call("owner", "POST", f"/comments/{legal}/decision", {"status": "replied"})
    assert bad.status_code == 422
    waiting = await t.made("viewer", "GET", "/comments/waiting", None)
    assert waiting == {"new": 1, "escalated": 0}

    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("community.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "community.comments.ingested",
        "community.comment.decided",
        "community.comment.decided",
        "community.comment.decided",
    ]

    # Another organization sees none of it.
    other = await team(client, test_db)
    assert await comments(other) == []
    r = await other.call("owner", "POST", f"/comments/{legal}/decision", {"status": "new"})
    assert r.status_code == 404
    r = await other.call("viewer", "GET", f"/comments/{legal}")
    assert r.status_code == 404


@pytest.mark.parametrize(
    ("text", "because"),
    [
        ("Loved our Munnar trip, thank you!", None),
        ("I was so impressed by the views", None),
        ("Where can I get pressed juice near the hotel?", None),
        ("I am a journalist writing about delays", "press or regulator (journalist)"),
        ("Will take LEGAL   action", "legal (legal action)"),
        ("मुझे रिफंड चाहिए", "refund or compensation (रिफंड)"),
        ("There was an accident, then they asked for a refund", "crisis or safety (accident)"),
    ],
)
def test_the_escalation_rule(text: str, because: str | None) -> None:
    match = escalation(text)
    assert (match.because() if match else None) == (
        f"escalation_terms@1: {because}" if because else None
    )


async def test_the_list_pages_in_status_order(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """Escalated, then new, then the rest, newest first within each (ties by id), read a
    page at a time with ``limit`` and ``offset``; a status lists only its own."""
    pub, post = await published(t, test_db, s3_store, days=0)
    ctx = OrgContext(UUID(t.org), "system", None)
    now = datetime.now(UTC)
    # Two comments share each moment, so the id decides between them.
    drafts = [
        CommentDraft(
            f"p-{i}", post, f"u-{i}", "Guest", f"Lovely trip {i}", now - timedelta(minutes=i // 2)
        )
        for i in range(16)
    ]
    today = str(now.date())
    window = {"resource": POST_METRICS, "window_start": today, "window_end": today}
    synced = await t.made(
        "owner", "POST", f"/integrations/{pub['integration_account_id']}/sync", window
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        account = await session.get(IntegrationAccount, UUID(pub["integration_account_id"]))
        assert account is not None
        await community.ingest(session, ctx, account, UUID(synced["sync_run_id"]), drafts)
    statuses = ["escalated", "new", "handled", "dismissed"]
    async with test_db.owner_engine.begin() as conn:
        for i in range(16):
            await conn.execute(
                text(
                    "UPDATE community_comment SET status = :s, decided_at = now()"
                    " WHERE brand_id = :b AND platform_comment_id = :p"
                ),
                {"s": statuses[(i * 3) % 4], "b": UUID(t.brand), "p": f"p-{i}"},
            )

    listed = await comments(t)
    assert len(listed) == 16
    rank = {"escalated": 0, "new": 1}
    # Newest first and the larger id first within a moment: sort the ties by id descending.
    want = sorted(
        sorted(listed, key=lambda c: c["id"], reverse=True),
        key=lambda c: (
            rank.get(c["status"], 2),
            -datetime.fromisoformat(c["commented_at"]).timestamp(),
        ),
    )
    assert [c["id"] for c in listed] == [c["id"] for c in want]
    paged: list[dict[str, Any]] = []
    for offset in range(0, 20, 5):
        paged += await comments(t, f"?limit=5&offset={offset}")
    assert [c["id"] for c in paged] == [c["id"] for c in listed]
    for status in statuses:
        mine = [c["id"] for c in listed if c["status"] == status]
        assert [c["id"] for c in await comments(t, f"?status={status}")] == mine
        assert [c["id"] for c in await comments(t, f"?status={status}&limit=2&offset=1")] == mine[
            1:3
        ]
    for bad in ("?limit=0", "?limit=201", "?offset=-1"):
        assert (await t.call("viewer", "GET", f"/comments{bad}")).status_code == 422


async def test_a_busy_sync_keeps_every_comment(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    # One INSERT of 2,500 comments would pass Postgres's 32,767 values per statement
    # (19 columns each); they are kept in batches, all of them, once.
    pub, post = await published(t, test_db, s3_store, days=0)
    ctx = OrgContext(UUID(t.org), "system", None)
    now = datetime.now(UTC)
    drafts = [
        CommentDraft(f"busy-{n}", post, f"u-{n}", "Asha R", f"Nice trip {n}", now)
        for n in range(2_500)
    ]
    today = str(now.date())
    window = {"resource": POST_METRICS, "window_start": today, "window_end": today}
    synced = await t.made(
        "owner", "POST", f"/integrations/{pub['integration_account_id']}/sync", window
    )
    run = UUID(synced["sync_run_id"])
    async with tenant_session(ctx, test_db.app_maker) as session:
        account = await session.get(IntegrationAccount, UUID(pub["integration_account_id"]))
        assert account is not None
        first = await community.ingest(session, ctx, account, run, drafts)
        replay = await community.ingest(session, ctx, account, run, drafts)
    assert (first.new, first.known) == (2_500, 0)
    assert (replay.new, replay.known) == (0, 2_500)
    assert len(first.added) == 2_500
