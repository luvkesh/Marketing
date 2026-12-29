"""Private messages on Instagram and Facebook Messenger (First Hello part 4, step 3): read
with the Conversations API (Graph API v26.0, read 2026-12-29) against a stand-in Graph API,
kept as their own channels, never answered yet, deleted from our copy when unsent, and
"can't read, and why" for each account. No test reaches Meta."""

import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from mos.community import messages
from mos.community.models import CommunityComment
from mos.connectors import meta_messages
from mos.connectors.facebook_pages import FacebookPages
from mos.connectors.instagram import Instagram
from mos.connectors.oauth import GRAPH
from mos.connectors.sdk import Account, AuthExpiredError, PermanentError, SyncWindow
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations import inbox_reads
from mos.integrations.models import IntegrationAccount
from mos.orchestration.activities import sync_and_keep
from mos.orchestration.types import SyncRequest
from tests.conftest import DbHandles
from tests.connector_conformance import demo_account
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_publications import connect

TOKEN = "EAAuser-token"  # noqa: S105 - a test value
PAGE_TOKEN = "EAApage-token"  # noqa: S105 - a test value
SECRET = "meta-app-secret-for-tests"  # noqa: S105 - a test value
IG = "17841405822304914"
PAGE = "101010"
NOW = datetime.now(UTC)
TODAY = NOW.date()


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S+0000")


class Graph:
    def __init__(self) -> None:
        self.refuse: int | None = None
        self.asked: list[dict[str, str]] = []
        recent, old = stamp(NOW - timedelta(minutes=3)), stamp(NOW - timedelta(days=9))
        self.chats: list[dict[str, Any]] = [
            {
                "id": "t_1",
                "updated_time": recent,
                "messages": {
                    "data": [
                        {
                            "id": "m_3",
                            "created_time": recent,
                            "message": "Thanks!",
                            "from": {"id": "brand", "username": "us"},
                        },
                        {
                            "id": "m_2",
                            "created_time": recent,
                            "message": "Price for two?",
                            "from": {"id": "u-1", "username": "traveller", "name": "Asha"},
                        },
                        {
                            "id": "m_1",
                            "created_time": old,
                            "message": "Hello long ago",
                            "from": {"id": "u-1", "username": "traveller"},
                        },
                    ]
                },
            },
            {"id": "t_2", "updated_time": int((NOW - timedelta(days=20)).timestamp())},
        ]

    def client(self, own: str) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            url = urlsplit(str(request.url))
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            path = url.path.removeprefix(urlsplit(GRAPH).path).strip("/")
            if path == "me/accounts":
                entry = {
                    "id": PAGE,
                    "access_token": PAGE_TOKEN,
                    "instagram_business_account": {"id": IG},
                }
                return httpx.Response(200, json={"data": [entry]})
            if path == PAGE and q.get("fields") == "access_token":
                return httpx.Response(200, json={"access_token": PAGE_TOKEN})
            if path == f"{PAGE}/conversations":
                assert q["access_token"] == PAGE_TOKEN
                self.asked.append(q)
                if self.refuse is not None:
                    return httpx.Response(403, json={"error": {"code": self.refuse}})
                for chat in self.chats:
                    for m in (chat.get("messages") or {}).get("data", []):
                        if m["from"]["id"] == "brand":
                            m["from"]["id"] = own
                return httpx.Response(200, json={"data": self.chats})
            return httpx.Response(400, json={"error": {"code": 100}})

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def account(ref: str) -> Account:
    return replace(demo_account(ref), access_token=SecretStr(TOKEN))


WINDOW = SyncWindow(TODAY - timedelta(days=1), TODAY)


# --- reading ---------------------------------------------------------------------------------


async def test_instagram_messages_through_the_linked_page_without_our_own() -> None:
    graph = Graph()
    result = await Instagram(graph.client(IG)).sync(account(IG), "messages", WINDOW)
    assert [
        (m.platform_comment_id, m.post_ref, m.author_name, m.channel) for m in result.comments
    ] == [("m_2", "t_1", "traveller", "instagram_dm")]
    (asked,) = graph.asked
    assert asked["platform"] == "instagram"
    assert "messages.limit(20)" in asked["fields"]
    assert PAGE_TOKEN not in result.raw.decode()
    assert meta_messages.parse(result.raw) == list(result.comments)


async def test_messenger_messages_with_the_page_token() -> None:
    graph = Graph()
    result = await FacebookPages(graph.client(PAGE)).sync(account(PAGE), "messages", WINDOW)
    assert [(m.platform_comment_id, m.channel) for m in result.comments] == [("m_2", "messenger")]
    assert graph.asked[0]["platform"] == "messenger"


async def test_a_missing_messaging_permission_says_why_and_keeps_the_account() -> None:
    graph = Graph()
    graph.refuse = 10
    with pytest.raises(PermanentError, match="instagram_manage_messages") as refused:
        await Instagram(graph.client(IG)).sync(account(IG), "messages", WINDOW)
    assert not isinstance(refused.value, AuthExpiredError)
    with pytest.raises(PermanentError, match="pages_messaging"):
        await FacebookPages(graph.client(PAGE)).sync(account(PAGE), "messages", WINDOW)


def test_meta_time_is_iso_or_unix() -> None:
    assert meta_messages.when(0) == datetime(1970, 1, 1, tzinfo=UTC)
    assert meta_messages.when("2026-12-29T10:00:00+0000") == datetime(2026, 12, 29, 10, tzinfo=UTC)
    assert meta_messages.when(None) is None
    assert meta_messages.when(True) is None


# --- kept, never answered yet, unsent --------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    settings = Settings(environment="ci", meta_app_secret=SecretStr(SECRET))
    async for c in make_client(test_db, store=s3_store, settings=settings):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def read_messages(
    t: Team, test_db: DbHandles, store: S3ObjectStore, account_id: str, days: int = 3
) -> list[CommunityComment]:
    request = SyncRequest(
        org_id=UUID(t.org),
        brand_id=UUID(t.brand),
        account_id=UUID(account_id),
        resource="messages",
        window_start=TODAY - timedelta(days=days),
        window_end=TODAY,
    )
    await sync_and_keep(test_db.app_maker, store, None, None, request)
    async with tenant_session(system(t), test_db.app_maker) as s:
        return list(
            await s.scalars(
                select(CommunityComment)
                .where(CommunityComment.integration_account_id == UUID(account_id))
                .order_by(CommunityComment.commented_at)
            )
        )


@pytest.mark.integration
async def test_practice_messages_are_their_own_channel_and_are_not_answered_yet(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    acct = await connect(t, "simulated_instagram", "ig-dm-1")
    # Days with chats: the twin draws none to two a day.
    found = await read_messages(t, test_db, s3_store, acct["id"], days=20)
    assert found, "the practice account had no messages in 20 days"
    assert {c.channel for c in found} == {"instagram_dm"}
    assert all(c.post_ref.startswith("simt_") for c in found)
    # Read again: nothing twice.
    again = await read_messages(t, test_db, s3_store, acct["id"], days=20)
    assert len(again) == len(found)
    # Replies to private messages come with First Hello's message switches.
    r = await t.call(
        "owner",
        "POST",
        f"/comments/{found[0].id}/replies",
        {"text": "Hi!", "idempotency_key": "dm-reply-1"},
    )
    assert (r.status_code, r.json()["code"]) == (422, "reply_not_supported")
    # The read is noted for Inbox.
    reads = (await t.call("viewer", "GET", "/inbox/reads")).json()
    assert [(x["resource"], x["status"], x["reason"]) for x in reads] == [
        ("messages", "reading", None)
    ]


@pytest.mark.integration
async def test_an_unsent_message_is_deleted_from_our_copy_at_once(
    client: AsyncClient, t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    acct = await connect(t, "simulated_instagram", "ig-dm-unsend")
    found = await read_messages(t, test_db, s3_store, acct["id"], days=20)
    gone = found[0]
    body = json.dumps(
        {
            "object": "instagram",
            "entry": [
                {
                    "id": "ig-dm-unsend",
                    "time": int(NOW.timestamp()),
                    "messaging": [
                        {
                            "sender": {"id": gone.author_ref},
                            "recipient": {"id": "ig-dm-unsend"},
                            "timestamp": int(NOW.timestamp() * 1000),
                            "message": {"mid": gone.platform_comment_id, "is_deleted": True},
                        }
                    ],
                }
            ],
        }
    ).encode()
    signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    r = await client.post(
        "/api/v1/hooks/meta", content=body, headers={"X-Hub-Signature-256": signature}
    )
    assert r.json()["new"] == 1
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(CommunityComment, gone.id)
        assert row is not None
        assert (row.text, row.status, row.note) == ("", "dismissed", messages.UNSENT)
        # Read again later: the words do not come back.
        others = [c for c in found if c.id != gone.id]
    await read_messages(t, test_db, s3_store, acct["id"], days=20)
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(CommunityComment, gone.id)
        assert row is not None
        assert row.text == ""
        kept = await s.scalars(
            select(CommunityComment.text).where(CommunityComment.id.in_([c.id for c in others]))
        )
        assert all(kept)


@pytest.mark.integration
async def test_cant_read_says_why_for_that_account_only(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    other = await team(client, test_db)
    acct = await connect(t, "simulated_facebook", "fb-reads-1")
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, UUID(acct["id"]))
        assert row is not None
        why = "Meta has not allowed reading private messages with this sign-in yet (code 10)."
        await inbox_reads.note(s, system(t), row, "messages", why)
        await inbox_reads.note(s, system(t), row, "post_comments", None)
        assert await inbox_reads.note(s, system(t), row, "post_metrics", None) is None
    reads = (await t.call("viewer", "GET", "/inbox/reads")).json()
    assert [(x["resource"], x["status"], x["reason"]) for x in reads] == [
        ("messages", "cant_read", why),
        ("post_comments", "reading", None),
    ]
    assert (await other.call("viewer", "GET", "/inbox/reads")).json() == []


async def test_the_window_is_bounded() -> None:
    long = SyncWindow(date(2026, 10, 1), date(2026, 12, 1))
    with pytest.raises(PermanentError):
        await Instagram(Graph().client(IG)).sync(account(IG), "messages", long)
