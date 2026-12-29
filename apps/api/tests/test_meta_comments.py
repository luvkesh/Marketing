"""Reading comments on a brand's own Instagram media and Facebook Page posts, and replying
to them (Graph API v26.0, read 2026-12-29; links in the connectors' README.md files),
against a stand-in Graph API. No test reaches Meta."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from mos.connectors import meta_comments
from mos.connectors.facebook_pages import FacebookPages
from mos.connectors.instagram import Instagram
from mos.connectors.oauth import GRAPH
from mos.connectors.sdk import Account, ApprovedAction, AuthExpiredError, PermanentError, SyncWindow
from tests.connector_conformance import demo_account

TOKEN = "EAAuser-token"  # noqa: S105 - a test value
PAGE_TOKEN = "EAApage-token"  # noqa: S105 - a test value
IG = "17841405822304914"
PAGE = "101010"
NOW = datetime.now(UTC)
TODAY = NOW.date()


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S+0000")


def media(ref: str, days: int, kind: str) -> dict[str, str]:
    return {"id": ref, "timestamp": stamp(NOW - timedelta(days=days)), "media_product_type": kind}


class Graph:
    """Answers the few calls the comment reads and replies make, as the docs show them."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.refuse: int | None = None
        self.replies: dict[str, dict[str, Any]] = {}
        self.media = [
            {
                "id": "1001",
                "timestamp": stamp(NOW - timedelta(days=2)),
                "media_product_type": "FEED",
            },
            {
                "id": "1002",
                "timestamp": stamp(NOW - timedelta(days=1)),
                "media_product_type": "STORY",
            },
            {
                "id": "1003",
                "timestamp": stamp(NOW - timedelta(days=60)),
                "media_product_type": "FEED",
            },
        ]
        today, old = stamp(NOW - timedelta(minutes=5)), stamp(NOW - timedelta(days=10))
        self.ig_comments = {
            "1001": [
                {
                    "id": "1781",
                    "text": "Is the Goa trip on?",
                    "timestamp": today,
                    "from": {"id": "u-1", "username": "traveller"},
                    "replies": {
                        "data": [
                            {
                                "id": "1782",
                                "text": "Yes it is",
                                "timestamp": today,
                                "from": {"id": IG, "username": "brand"},
                            },
                            {
                                "id": "1783",
                                "text": "Me too!",
                                "timestamp": today,
                                "from": {"id": "u-2", "username": "friend"},
                            },
                        ]
                    },
                },
                {"id": "1784", "text": "Old one", "timestamp": old, "from": {"id": "u-3"}},
            ],
            "1003": [{"id": "1789", "text": "never read", "timestamp": today}],
        }
        self.posts = [
            {"id": f"{PAGE}_1", "created_time": stamp(NOW - timedelta(days=3))},
            {"id": f"{PAGE}_2", "created_time": stamp(NOW - timedelta(days=90))},
        ]
        self.fb_comments = [
            {
                "id": "1_11",
                "message": "Price for two?",
                "created_time": today,
                "from": {"id": "p-1", "name": "Asha"},
            },
            {
                "id": "1_12",
                "message": "Thanks",
                "created_time": today,
                "from": {"id": PAGE, "name": "Brand"},
                "parent": {"id": "1_11"},
            },
            {
                "id": "1_13",
                "message": "Same question",
                "created_time": today,
                "parent": {"id": "1_11"},
            },
        ]

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        path = url.path.removeprefix(urlsplit(GRAPH).path).strip("/")
        if self.refuse is not None and path.endswith("/comments") and request.method == "GET":
            return httpx.Response(403, json={"error": {"code": self.refuse}})
        if path == PAGE and q.get("fields") == "access_token":
            return httpx.Response(200, json={"access_token": PAGE_TOKEN, "id": PAGE})
        if path == f"{IG}/media":
            assert q["access_token"] == TOKEN
            return httpx.Response(200, json={"data": self.media, "paging": {"cursors": {}}})
        on = path.split("/")[0]
        if path.endswith("/comments") and request.method == "GET" and on in self.ig_comments:
            assert "replies{" in q["fields"]
            return httpx.Response(200, json={"data": self.ig_comments[on]})
        if path == f"{PAGE}/posts":
            assert q["access_token"] == PAGE_TOKEN
            return httpx.Response(200, json={"data": self.posts})
        if path == f"{PAGE}_1/comments" and request.method == "GET":
            assert q["filter"] == "stream"
            return httpx.Response(200, json={"data": self.fb_comments})
        if request.method == "POST" and path.endswith(("/replies", "/comments")):
            ref = f"r-{len(self.replies) + 1}"
            self.replies[ref] = {
                "id": ref,
                "on": path,
                "text": form["message"],
                "token": q["access_token"],
            }
            return httpx.Response(200, json={"id": ref})
        if path in self.replies:
            r = self.replies[path]
            return httpx.Response(
                200,
                json={"id": r["id"], "text": r["text"], "message": r["text"], "from": {"id": PAGE}},
            )
        return httpx.Response(400, json={"error": {"code": 100, "error_subcode": 33}})


def account(ref: str) -> Account:
    return replace(demo_account(ref), access_token=SecretStr(TOKEN))


def window() -> SyncWindow:
    return SyncWindow(TODAY - timedelta(days=1), TODAY)


def reply(comment: str, text: str = "Yes, it runs every Friday.", **more: str) -> ApprovedAction:
    return ApprovedAction(
        action_request_id=uuid4(),
        action_type="community.reply",
        payload_hash="h",
        idempotency_key="reply:1:1",
        payload={"reply_id": "1", "post_ref": "1001", "comment_ref": comment, "text": text, **more},
    )


async def test_instagram_comments_of_recent_posts_in_the_window_without_our_own() -> None:
    graph = Graph()
    result = await Instagram(graph.client()).sync(account(IG), "post_comments", window())
    assert [(c.platform_comment_id, c.parent_ref, c.author_name) for c in result.comments] == [
        ("1781", None, "traveller"),
        ("1783", "1781", "friend"),
    ]
    assert all(c.post_ref == "1001" for c in result.comments)
    # The stored payload names the posts read and holds no token; comments come from it.
    stored = json.loads(result.raw)
    assert stored["posts"] == ["1001"]
    assert TOKEN not in result.raw.decode()
    assert meta_comments.parse(result.raw) == list(result.comments)


async def test_facebook_comments_and_replies_with_the_page_token() -> None:
    graph = Graph()
    result = await FacebookPages(graph.client()).sync(account(PAGE), "post_comments", window())
    assert [(c.platform_comment_id, c.parent_ref, c.author_ref) for c in result.comments] == [
        ("1_11", None, "p-1"),
        # A commenter Meta does not name is kept, as nobody in particular.
        ("1_13", "1_11", meta_comments.NOBODY),
    ]
    assert PAGE_TOKEN not in result.raw.decode()


@pytest.mark.parametrize("code", [10, 200])
async def test_a_missing_permission_says_why_and_does_not_expire_the_account(code: int) -> None:
    graph = Graph()
    graph.refuse = code
    with pytest.raises(PermanentError) as refused:
        await Instagram(graph.client()).sync(account(IG), "post_comments", window())
    assert "instagram_manage_comments" in str(refused.value)
    assert not isinstance(refused.value, AuthExpiredError)
    with pytest.raises(PermanentError, match="pages_read_user_content"):
        await FacebookPages(graph.client()).sync(account(PAGE), "post_comments", window())
    # An expired token still asks for a new sign-in.
    graph.refuse = 190
    with pytest.raises(AuthExpiredError):
        await Instagram(graph.client()).sync(account(IG), "post_comments", window())


async def test_a_long_window_is_refused() -> None:
    long = SyncWindow(date(2026, 10, 1), date(2026, 12, 1))
    with pytest.raises(PermanentError):
        await Instagram(Graph().client()).sync(account(IG), "post_comments", long)


async def test_instagram_replies_go_to_the_top_level_comment_and_are_read_back() -> None:
    graph = Graph()
    ig = Instagram(graph.client())
    made = await ig.execute(account(IG), reply("1783", parent_ref="1781"))
    assert made.status == "succeeded"
    (sent,) = graph.replies.values()
    assert (sent["on"], sent["text"], sent["token"]) == (
        "1781/replies",
        "Yes, it runs every Friday.",
        TOKEN,
    )
    checked = await ig.verify_execution(account(IG), reply("1783", parent_ref="1781"), made)
    assert checked.verified, checked.detail
    other = await ig.verify_execution(account(IG), reply("1783", "Other words"), made)
    assert not other.verified
    with pytest.raises(PermanentError):
        await ig.execute(account(IG), reply("1781", "  "))


async def test_facebook_replies_as_the_page() -> None:
    graph = Graph()
    fb = FacebookPages(graph.client())
    made = await fb.execute(account(PAGE), reply("1_11"))
    (sent,) = graph.replies.values()
    assert (sent["on"], sent["token"]) == ("1_11/comments", PAGE_TOKEN)
    checked = await fb.verify_execution(account(PAGE), reply("1_11"), made)
    assert checked.verified, checked.detail
