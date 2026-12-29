"""Replies to Instagram and Messenger private messages (First Hello part 4, step 5a):
``community.message_reply`` through the Action Gateway, sent with Meta's Send API
(read 2026-12-29) to the chat's customer, whose id never enters the request. Code keeps
Meta's windows: 24 hours for anyone, 7 days with the HUMAN_AGENT tag for a person only."""

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import update

from mos.community import replies
from mos.community.models import CommunityComment
from mos.connectors import meta_messages
from mos.connectors.facebook_pages import FacebookPages
from mos.connectors.instagram import Instagram
from mos.connectors.oauth import GRAPH
from mos.connectors.sdk import ApprovedAction, PermanentError
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance.catalog import ACTION_TYPES
from mos.governance.models import ActionRequest
from tests.conftest import DbHandles
from tests.connector_conformance import demo_account
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community_replies import send
from tests.test_meta_messages import read_messages, system
from tests.test_publications import connect
from tests.test_publish_engine import twin

TOKEN = "EAAuser-token"  # noqa: S105 - a test value
PAGE_TOKEN = "EAApage-token"  # noqa: S105 - a test value
IG = "17841405822304914"
PAGE = "101010"


class SendApi:
    """A stand-in Graph API for the Send API and reading a message back."""

    def __init__(self, own: str) -> None:
        self.own = own
        self.sent: list[dict[str, str]] = []
        self.messages: dict[str, dict[str, Any]] = {}
        self.lose = False

    def client(self) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            url = urlsplit(str(request.url))
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            path = url.path.removeprefix(urlsplit(GRAPH).path).strip("/")
            if path == "me/accounts":
                entry = {"id": PAGE, "access_token": PAGE_TOKEN}
                entry["instagram_business_account"] = {"id": IG}  # type: ignore[assignment]
                return httpx.Response(200, json={"data": [entry]})
            if path == PAGE and q.get("fields") == "access_token":
                return httpx.Response(200, json={"access_token": PAGE_TOKEN})
            assert q["access_token"] == PAGE_TOKEN
            if request.method == "POST" and path == f"{PAGE}/messages":
                form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
                self.sent.append(form)
                mid = f"m_{len(self.sent)}"
                self.messages[mid] = {
                    "id": mid,
                    "message": json.loads(form["message"])["text"],
                    "from": {"id": self.own},
                    "created_time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+0000"),
                }
                if self.lose:
                    raise httpx.ReadTimeout("lost", request=request)
                to = json.loads(form["recipient"])["id"]
                return httpx.Response(200, json={"recipient_id": to, "message_id": mid})
            if path in self.messages:
                return httpx.Response(200, json=self.messages[path])
            if path == "t_1":
                return httpx.Response(
                    200, json={"messages": {"data": list(self.messages.values())}}
                )
            return httpx.Response(400, json={"error": {"code": 100, "error_subcode": 33}})

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def message_reply(text: str = "Happy to help!", **payload: object) -> ApprovedAction:
    return ApprovedAction(
        action_request_id=uuid4(),
        action_type=meta_messages.REPLY,
        payload={"post_ref": "t_1", "comment_ref": "m_2", "text": text, **payload},
        payload_hash="h",
        idempotency_key=f"reply:{uuid4()}:1",
        recipient="6543210",
    )


@pytest.mark.parametrize(
    ("make", "own"), [(Instagram, IG), (FacebookPages, PAGE)], ids=["instagram", "messenger"]
)
async def test_a_reply_goes_with_the_send_api_and_reads_back(make: Any, own: str) -> None:
    api = SendApi(own)
    connector = make(api.client())
    account = replace(demo_account(own), access_token=SecretStr(TOKEN))
    action = message_reply()
    assert await connector.find_published(account, action) is None
    done = await connector.execute(account, action)
    assert (done.status, done.platform_ref) == ("succeeded", "m_1")
    (form,) = api.sent
    assert json.loads(form["recipient"]) == {"id": "6543210"}
    assert json.loads(form["message"]) == {"text": "Happy to help!"}
    assert (form["messaging_type"], form.get("tag")) == ("RESPONSE", None)
    assert (await connector.verify_execution(account, action, done)).verified
    found = await connector.find_published(account, action)
    assert found is not None
    assert found.platform_ref == "m_1"
    # A person's reply after 24 hours carries Meta's HUMAN_AGENT tag.
    await connector.execute(account, message_reply(human_agent=True))
    assert (api.sent[-1]["messaging_type"], api.sent[-1]["tag"]) == ("MESSAGE_TAG", "HUMAN_AGENT")
    # Never without the customer's id or words.
    with pytest.raises(PermanentError, match="sender id"):
        await connector.execute(account, replace(action, recipient=None))
    with pytest.raises(PermanentError, match="empty"):
        await connector.execute(account, message_reply(" "))


def test_the_action_is_a_public_facing_community_reply() -> None:
    action = ACTION_TYPES["community.message_reply"]
    assert action.public_facing
    assert action.departments == frozenset({"community"})
    assert action.channels is not None
    assert action.channels == frozenset({"instagram", "facebook"})
    # Instagram measures a private reply in bytes of UTF-8.
    assert replies.reply_length("instagram_dm", "é" * 600) == 1200
    assert replies.reply_limit("instagram_dm") == 1000
    assert replies.reply_limit("messenger") == 1999


# --- through the gateway, on a practice account ----------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def newest_message(
    t: Team, test_db: DbHandles, store: S3ObjectStore, ref: str, ago: timedelta
) -> CommunityComment:
    """The newest message of one chat on a practice Instagram account, its whole chat moved
    ``ago`` into the past."""
    account = await connect(t, "simulated_instagram", ref)
    dms = await read_messages(t, test_db, store, account["id"], days=20)
    one = max(dms, key=lambda c: c.commented_at)
    async with tenant_session(system(t), test_db.app_maker) as s:
        await s.execute(
            update(CommunityComment)
            .where(
                CommunityComment.integration_account_id == one.integration_account_id,
                CommunityComment.post_ref == one.post_ref,
            )
            .values(
                commented_at=datetime.now(UTC) - ago,
                status="new",
            )
        )
    return one


async def asked_payload(t: Team, test_db: DbHandles, request_id: str) -> dict[str, Any]:
    async with tenant_session(system(t), test_db.app_maker) as s:
        asked = await s.get(ActionRequest, UUID(request_id))
        assert asked is not None
        return dict(asked.payload)


def body(text: str) -> dict[str, str]:
    return {"text": text, "idempotency_key": f"reply-{uuid4()}"}


@pytest.mark.integration
async def test_a_persons_reply_inside_24_hours_goes_to_the_customer(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-dm-{uuid4().hex[:8]}"
    one = await newest_message(t, test_db, s3_store, ref, timedelta(hours=2))
    queued = await t.made("marketer", "POST", f"/comments/{one.id}/replies", body("Hi! Yes."))
    status = await send(t, test_db, s3_store, queued["id"])
    sent = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    assert status == "sent", sent["reason"]
    (made,) = twin().replies(ref, queued["id"])
    assert twin().reply_to(made) == (one.author_ref, False)
    r = await t.call("owner", "GET", "/action-requests")
    sent = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    (request,) = [a for a in r.json() if a["id"] == sent["action_request_id"]]
    assert (request["action_type"], request["channel"]) == ("community.message_reply", "instagram")
    # The customer's id is given to the worker for the one call, never kept in the request.
    payload = await asked_payload(t, test_db, request["id"])
    assert one.author_ref not in json.dumps([payload, request])
    assert "human_agent" not in payload
    comment = await t.made("viewer", "GET", f"/comments/{one.id}", None)
    assert comment["status"] == "handled"


@pytest.mark.integration
async def test_after_24_hours_only_a_person_answers_with_the_human_agent_tag(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-dm-{uuid4().hex[:8]}"
    one = await newest_message(t, test_db, s3_store, ref, timedelta(days=3))
    queued = await t.made("marketer", "POST", f"/comments/{one.id}/replies", body("Sorry, late!"))
    assert await send(t, test_db, s3_store, queued["id"]) == "sent"
    (made,) = twin().replies(ref, queued["id"])
    assert twin().reply_to(made) == (one.author_ref, True)
    sent = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    assert (await asked_payload(t, test_db, sent["action_request_id"]))["human_agent"] is True
    # An agent may not answer after 24 hours at all.
    async with tenant_session(system(t), test_db.app_maker) as s:
        fresh = await s.get(CommunityComment, one.id)
        assert fresh is not None
        fresh.status = "new"
        with pytest.raises(ProblemError) as refused:
            await replies.request_as_agent(
                s,
                system(t),
                fresh,
                text="Thanks!",
                agent_ref="d9.community_manager@4",
                starter=UUID(queued["requested_by"]),
                idempotency_key=f"agent-{uuid4()}",
            )
    assert refused.value.code == "window_closed"


@pytest.mark.integration
async def test_after_7_days_nobody_can_reply(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    one = await newest_message(t, test_db, s3_store, f"ig-dm-{uuid4().hex[:8]}", timedelta(days=8))
    r = await t.call("marketer", "POST", f"/comments/{one.id}/replies", body("Hello?"))
    assert (r.status_code, r.json()["code"]) == (409, "window_closed")
