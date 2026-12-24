"""A worker stopped during an outside send (t5-02): the send is committed as begun before
the platform is called, so the retry sees it and never sends it a second time. Where the
platform can be read, the retry finds what the first attempt made; where it can't, the
item is held as "outcome unknown" for a person to check."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID, uuid4

import pytest

from mos.community import replies
from mos.connectors.sdk import Account, ApprovedAction, ExecutionResult
from mos.core.db import OrgContext, stepped_session
from mos.core.storage import S3ObjectStore
from mos.integrations import worker
from tests import test_community_replies as comments
from tests.conftest import DbHandles
from tests.test_calendar import Team
from tests.test_community_replies import body, commented, system
from tests.test_publish_engine import TOKENS, twin

pytestmark = pytest.mark.integration

client = comments.client
t = comments.t


@contextmanager
def worker_stops_after_send(connector: Any) -> Iterator[list[str]]:
    """The platform takes the action, then the worker is stopped (a deploy, OOM or
    shutdown) before the answer is committed. Yields the action types it took."""
    took: list[str] = []
    original = type(connector).execute

    async def stopping(me: Any, account: Account, action: ApprovedAction) -> ExecutionResult:
        await original(me, account, action)
        took.append(action.action_type)
        raise asyncio.CancelledError

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(type(connector), "execute", stopping)
        yield took


async def _reply(
    ctx: OrgContext, test_db: DbHandles, store: S3ObjectStore, reply_id: UUID
) -> replies.ReplyAttempt:
    async with stepped_session(ctx, test_db.app_maker) as session:
        return await replies.attempt(session, ctx, store, TOKENS, reply_id, steps=True)


async def test_a_comment_reply_is_not_sent_twice_after_the_worker_stops(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    _, _, (comment,) = await commented(t, test_db, s3_store, ref, "Lovely view!")
    queued = await t.made("marketer", "POST", f"/comments/{comment['id']}/replies", body("Thanks!"))
    ctx = system(t)
    reply_id = UUID(queued["id"])
    with worker_stops_after_send(twin()) as took, pytest.raises(asyncio.CancelledError):
        await _reply(ctx, test_db, s3_store, reply_id)
    assert took == ["community.reply"]
    assert len(twin().replies(ref)) == 1
    # Temporal retries: the begun send is found and kept as unknown, not sent again.
    first = await _reply(ctx, test_db, s3_store, reply_id)
    assert (first.status, first.final) == ("unknown", False)
    # The next attempt reads the platform and finds the reply the stopped one made.
    second = await _reply(ctx, test_db, s3_store, reply_id)
    assert second.status == "sent"
    assert len(twin().replies(ref)) == 1


async def test_a_retry_while_the_first_attempt_is_still_sending_waits(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """An activity retried while its first attempt is still alive (a timeout) finds the
    send locked, waits and sends nothing; the first attempt then records its answer."""
    ref = f"ig-{uuid4().hex[:8]}"
    _, _, (comment,) = await commented(t, test_db, s3_store, ref, "Lovely view!")
    queued = await t.made("marketer", "POST", f"/comments/{comment['id']}/replies", body("Hi!"))
    ctx = system(t)
    reply_id = UUID(queued["id"])
    sending, go = asyncio.Event(), asyncio.Event()
    connector = twin()
    original = type(connector).execute

    async def slow(me: Any, account: Account, action: ApprovedAction) -> ExecutionResult:
        sending.set()
        await go.wait()
        return await original(me, account, action)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(type(connector), "execute", slow)
        first = asyncio.create_task(_reply(ctx, test_db, s3_store, reply_id))
        await asyncio.wait_for(sending.wait(), 10)
        second = await _reply(ctx, test_db, s3_store, reply_id)
        assert second.retry_after_seconds == worker.IN_FLIGHT_WAIT_SECONDS
        assert not second.final
        go.set()
        done = await first
    assert done.status == "sent"
    assert len(twin().replies(ref)) == 1
