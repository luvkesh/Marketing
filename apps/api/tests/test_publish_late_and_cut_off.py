"""Publishing when time passes (findings t1-01, t1-02, t1-03, t3-01): a send cut off mid-way
(a worker stopped, a timeout) is never sent blindly again, and a post found more than
``publish_late_limit_hours`` past its time is held for a new time, with its planner told;
under the limit it goes out and says how late."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors.sdk import ExecutionResult
from mos.connectors.simulated.publishing import SimulatedPublisher
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.publishing import engine
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_publish_engine import (
    ask_approval_for_posts,
    attempt,
    decide,
    executions,
    get,
    scheduled,
    twin,
)

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def _alerts(t: Team, client: AsyncClient, who: str) -> list[dict[str, Any]]:
    r = await client.get(f"/api/v1/orgs/{t.org}/alerts", headers=auth(t.subs[who]))
    assert r.status_code == 200, r.text
    return sorted(r.json()["alerts"], key=lambda a: (a["created_at"], a["id"]))


async def _sending_events(t: Team, test_db: DbHandles, pub: dict[str, Any]) -> list[str]:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        return list(
            await s.scalars(
                select(AuditEvent.action)
                .where(
                    AuditEvent.entity_id == UUID(pub["id"]),
                    AuditEvent.action.in_([engine.SENDING_EVENT, engine.NOT_SENT_EVENT]),
                )
                .order_by(AuditEvent.seq)
            )
        )


async def test_a_send_cut_off_after_the_platform_took_it_is_read_not_sent_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    original = SimulatedPublisher.execute

    async def sent_then_stopped(self: Any, account: Any, action: Any) -> Any:
        await original(self, account, action)
        # The platform has the post; the worker is stopped before the answer is recorded.
        raise asyncio.CancelledError

    monkeypatch.setattr(SimulatedPublisher, "execute", sent_then_stopped)
    with pytest.raises(asyncio.CancelledError):
        await attempt(t, test_db, s3_store, pub)
    monkeypatch.setattr(SimulatedPublisher, "execute", original)
    # The send's transaction rolled back, but the mark made before it is kept.
    row = await get(t, pub)
    assert (row["status"], row["attempts"]) == ("publishing", 0)
    assert await executions(test_db, t, pub) == []
    assert await _sending_events(t, test_db, pub) == [engine.SENDING_EVENT]

    # Temporal tries the activity again: the account is read first and the post found.
    again = await attempt(t, test_db, s3_store, pub)
    assert (again.status, again.final) == ("published", True)
    assert twin().sent(ref, pub["id"]) == 1
    assert len(twin().posts(ref, pub["id"])) == 1
    assert await executions(test_db, t, pub) == ["1:succeeded"]
    row = await get(t, pub)
    assert row["external_id"] == twin().posts(ref, pub["id"])[0]
    assert row["verified_at"] is not None


async def test_a_send_cut_off_before_it_reached_the_platform_goes_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    original = SimulatedPublisher.execute

    async def stopped(self: Any, account: Any, action: Any) -> Any:
        raise asyncio.CancelledError

    monkeypatch.setattr(SimulatedPublisher, "execute", stopped)
    with pytest.raises(asyncio.CancelledError):
        await attempt(t, test_db, s3_store, pub)
    monkeypatch.setattr(SimulatedPublisher, "execute", original)
    # Read first: nothing there, so it is sent, once.
    assert (await attempt(t, test_db, s3_store, pub)).status == "published"
    assert len(twin().posts(ref, pub["id"])) == 1


async def test_a_cut_off_send_on_a_platform_that_cannot_be_read_waits_for_a_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    original = SimulatedPublisher.execute

    async def sent_then_stopped(self: Any, account: Any, action: Any) -> Any:
        await original(self, account, action)
        raise asyncio.CancelledError

    async def cannot_read(self: Any, account: Any, action: Any) -> ExecutionResult:
        return ExecutionResult("unknown", None, b"", "this platform cannot be searched")

    monkeypatch.setattr(SimulatedPublisher, "execute", sent_then_stopped)
    with pytest.raises(asyncio.CancelledError):
        await attempt(t, test_db, s3_store, pub)
    monkeypatch.setattr(SimulatedPublisher, "execute", original)
    monkeypatch.setattr(SimulatedPublisher, "find_published", cannot_read)
    second = await attempt(t, test_db, s3_store, pub)
    assert second.status == "unknown"
    third = await attempt(t, test_db, s3_store, pub)
    assert (third.status, third.final) == ("unknown", True)
    assert (await get(t, pub))["reason"].endswith(
        "look for the post there before doing anything else."
    )
    # Never sent a second time.
    assert twin().sent(ref, pub["id"]) == 1
    assert len(twin().posts(ref, pub["id"])) == 1


async def test_a_post_far_past_its_time_is_held_and_its_planner_told(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    due = datetime.fromisoformat(pub["scheduled_at"])
    # The workers were down for ten days.
    held = await attempt(t, test_db, s3_store, pub, now=due + timedelta(days=10))
    assert (held.status, held.final) == ("held", True)
    row = await get(t, pub)
    assert row["reason"] == "Missed its time by more than 6 hours. Pick a new time."
    assert engine.late_text(engine.late_limit()) == row["reason"]
    assert twin().sent(ref, pub["id"]) == 0
    assert await executions(test_db, t, pub) == []
    (alert,) = [a for a in await _alerts(t, client, "marketer") if "missed" in a["title"]]
    assert alert["title"] == "A post missed its time and was held"
    assert alert["body"].endswith(row["reason"])
    assert alert["link_path"].endswith(f"/studio/adaptations/{row['adaptation_id']}")
    assert alert["read_at"] is None
    # Nobody else is told.
    assert not [a for a in await _alerts(t, client, "approver") if "missed" in a["title"]]

    # Just past the limit is held too; the limit is the one setting.
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    due = datetime.fromisoformat(pub["scheduled_at"])
    limit = engine.late_limit()
    assert limit == timedelta(hours=6)
    over = await attempt(t, test_db, s3_store, pub, now=due + limit + timedelta(minutes=1))
    assert over.status == "held"

    # A new time releases it, and it goes out at that time.
    later = datetime.now(UTC) + timedelta(hours=1)
    moved = await t.made(
        "marketer",
        "POST",
        f"/publications/{pub['id']}/reschedule",
        {"scheduled_at": later.isoformat()},
    )
    assert moved["status"] == "scheduled"
    assert (await attempt(t, test_db, s3_store, pub)).status == "published"
    assert len(twin().posts(ref, pub["id"])) == 1


async def test_a_post_a_little_late_goes_out_and_says_how_late(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    due = datetime.fromisoformat(pub["scheduled_at"])
    done = await attempt(t, test_db, s3_store, pub, now=due + timedelta(hours=2, minutes=10))
    assert done.status == "published"
    row = await get(t, pub)
    assert row["reason"] == "Went out 2 h 10 min after its time."
    assert row["send_by"] is not None
    assert datetime.fromisoformat(row["send_by"]) == due + timedelta(hours=6)
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        data = await s.scalar(
            select(AuditEvent.data)
            .where(
                AuditEvent.entity_id == UUID(pub["id"]),
                AuditEvent.action == "publishing.publication.published",
            )
            .order_by(AuditEvent.seq.desc())
            .limit(1)
        )
    assert data is not None
    assert data["late_seconds"] == 2 * 3600 + 600

    # On time: no note.
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    assert (await attempt(t, test_db, s3_store, pub)).status == "published"
    assert (await get(t, pub))["reason"] is None


async def test_a_post_approved_after_its_time_goes_only_within_the_limit(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    await ask_approval_for_posts(t, client)
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    assert pub["status"] == "awaiting_approval"
    due = datetime.fromisoformat(pub["scheduled_at"])
    # Approved 40 hours after its time: held for a new time, not sent.
    await decide(t, test_db, pub, "approve")
    late = await attempt(t, test_db, s3_store, pub, now=due + timedelta(hours=40))
    assert (late.status, late.final) == ("held", True)
    assert (await get(t, pub))["reason"] == engine.late_text(engine.late_limit())
    assert twin().sent(ref, pub["id"]) == 0

    # Approved an hour after its time: it goes out, an hour late.
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref)
    due = datetime.fromisoformat(pub["scheduled_at"])
    await decide(t, test_db, pub, "approve")
    done = await attempt(t, test_db, s3_store, pub, now=due + timedelta(hours=1))
    assert done.status == "published"
    assert (await get(t, pub))["reason"] == "Went out 1 h after its time."
