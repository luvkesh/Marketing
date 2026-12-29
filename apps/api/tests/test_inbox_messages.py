"""Inbox and Comments & messages with private messages (First Hello part 4, step 4): the
All / Comments / Private messages choice, the Instagram / Facebook filter, and the whole
chat with who sent each reply and the time left to answer."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.community.models import CommunityReply
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_meta_messages import read_messages, system
from tests.test_publications import connect
from tests.test_trend_flow import owner_ctx

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def test_private_messages_are_their_own_choice_and_follow_the_platform_filter(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ig = await connect(t, "simulated_instagram", "ig-inbox-1")
    fb = await connect(t, "simulated_facebook", "fb-inbox-1")
    dms = await read_messages(t, test_db, s3_store, ig["id"], days=20)
    chats = await read_messages(t, test_db, s3_store, fb["id"], days=20)
    assert dms
    assert chats
    waiting = [c for c in dms if c.status in ("new", "escalated")]

    inbox = (await t.call("viewer", "GET", "/inbox?kind=message")).json()
    channels = {i["channel"] for i in inbox["items"]}
    assert channels == {"instagram_dm", "messenger"}
    assert all(i["kind"] == "message" for i in inbox["items"])
    # Meta's 24 hours from the customer's newest message in the chat.
    first = next(i for i in inbox["items"] if i["channel"] == "instagram_dm")
    assert first["window_closes_at"] is not None

    only_ig = (await t.call("viewer", "GET", "/inbox?platform=instagram")).json()
    assert {i["channel"] for i in only_ig["items"]} == {"instagram_dm"}
    assert only_ig["counts"]["message"] == len(waiting)
    assert only_ig["counts"]["review"] == 0
    assert (await t.call("viewer", "GET", "/inbox?platform=tiktok")).status_code == 422

    listed = (await t.call("viewer", "GET", "/comments?kind=messages&platform=facebook")).json()
    assert {c["channel"] for c in listed} == {"messenger"}
    assert (await t.call("viewer", "GET", "/comments?kind=comments")).json() == []


async def test_a_chat_shows_every_line_and_who_sent_each_reply(
    client: AsyncClient,
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    ig = await connect(t, "simulated_instagram", "ig-chat-1")
    dms = await read_messages(t, test_db, s3_store, ig["id"], days=20)
    one = dms[-1]
    same_chat = [c for c in dms if c.post_ref == one.post_ref]
    owner = await owner_ctx(t)
    assert owner.user_id is not None
    at = one.commented_at + timedelta(minutes=1)
    async with tenant_session(system(t), test_db.app_maker) as s:
        for n, agent in enumerate((None, "d9.community_manager@4")):
            s.add(
                CommunityReply(
                    id=uuid7(),
                    organization_id=UUID(t.org),
                    brand_id=UUID(t.brand),
                    comment_id=one.id,
                    integration_account_id=UUID(ig["id"]),
                    channel=one.channel,
                    text=f"Reply {n}",
                    on_escalated=False,
                    status="sent",
                    idempotency_key=f"chat-test-{n}",
                    attempts=1,
                    external_id=f"r-{n}",
                    verified_at=at + timedelta(seconds=n),
                    data_realm="demo",
                    requested_by=owner.user_id,
                    requested_by_agent=agent,
                )
            )
    r = await t.call("viewer", "GET", f"/inbox/chats/{one.id}")
    assert r.status_code == 200, r.text
    chat = r.json()
    assert chat["channel"] == "instagram_dm"
    customer = [line for line in chat["lines"] if line["side"] == "customer"]
    assert [line["id"] for line in customer] == [str(c.id) for c in same_chat]
    brand = [(line["sent_by"], line["text"]) for line in chat["lines"] if line["side"] == "brand"]
    assert brand == [("person", "Reply 0"), ("first_hello", "Reply 1")]
    newest = max(c.commented_at for c in same_chat)
    closes = datetime.fromisoformat(chat["window_closes_at"])
    assert closes == (newest + timedelta(hours=24)).astimezone(UTC)
    # Another organization cannot open it; a comment is not a chat.
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", f"/inbox/chats/{one.id}")).status_code == 404
