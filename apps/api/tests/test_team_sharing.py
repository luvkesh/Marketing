"""Team Megaphone (``mos.advocacy``): staff share approved posts from their own accounts, by
their own choice, each with their own tracked link, and the business sees who brought in
clicks."""

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.advocacy import service
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.paylinks.models import TrackedLink
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master
from tests.test_publications import approved_adaptation
from tests.test_tracked_links import api_path

SITE = "https://hillstays.example/offers/diwali"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def test_the_suggested_words_are_the_posts_own_words_then_its_hashtags() -> None:
    words = service._words({"text": " Cool hills ", "hashtags": ["monsoon", "#travel"]})
    assert words == "Cool hills\n\n#monsoon #travel"
    assert service._words({"items": ["a", "b"]}) == ""
    long = "Planning a December break? Book early and we'll hold your favourite room."
    cut = "Planning a December break? Book early and we'll hold your…"
    assert service._first_words(long) == cut


async def offer(t: Team, post: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return await t.made(
        "marketer", "POST", "/share-packs", {"adaptation_id": post["id"], "url": SITE, **fields}
    )


@pytest.mark.integration
async def test_only_an_approved_post_is_offered_and_only_once_at_a_time(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    post = await approved_adaptation(t, test_db)
    body = {"adaptation_id": post["id"], "url": SITE}
    assert (await t.call("viewer", "POST", "/share-packs", body)).status_code == 403
    bad = await t.call("marketer", "POST", "/share-packs", {**body, "url": "http://x.example/"})
    assert problem(bad) == (422, "invalid_url")
    unknown = await t.call(
        "marketer", "POST", "/share-packs", {**body, "adaptation_id": str(uuid4())}
    )
    assert unknown.status_code == 404
    draft = (await adapt(t, await approved_master(t), channel="facebook")).json()
    not_yet = await t.call(
        "marketer", "POST", "/share-packs", {**body, "adaptation_id": draft["id"]}
    )
    assert problem(not_yet) == (409, "not_approved")

    pack = await offer(t, post)
    assert (pack["status"], pack["message"], pack["title"]) == (
        "active",
        "Cool hills",
        "Cool hills",
    )
    assert pack["asset_version_ids"] == post["asset_version_ids"]
    assert (pack["my_link"], pack["team_clicks"], pack["post_url"]) == (None, 0, None)
    again = await t.call("marketer", "POST", "/share-packs", body)
    assert problem(again) == (409, "already_offered")

    assert (await t.call("viewer", "POST", f"/share-packs/{pack['id']}/close")).status_code == 403
    closed = await t.made("marketer", "POST", f"/share-packs/{pack['id']}/close", None)
    assert closed["status"] == "closed"
    assert closed["closed_at"] is not None
    # Closed, the same post can be offered again (with other words).
    other = await offer(t, post, message="Our new monsoon stays", title="Monsoon")
    assert (other["message"], other["title"]) == ("Our new monsoon stays", "Monsoon")
    listed = (await t.call("viewer", "GET", "/share-packs")).json()
    assert [p["id"] for p in listed] == [other["id"], pack["id"]]
    active = (await t.call("viewer", "GET", "/share-packs?status=active")).json()
    assert [p["id"] for p in active] == [other["id"]]
    count = await t.made("viewer", "GET", "/share-packs/count?status=closed", None)
    assert count == {"count": 1}


@pytest.mark.integration
async def test_sharing_is_each_persons_own_choice_and_their_link_counts_their_clicks(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    post = await approved_adaptation(t, test_db)
    pack = await offer(t, post)
    mine = f"/share-packs/{pack['id']}/my-link"
    taps = f"/share-packs/{pack['id']}/taps"

    # Not joined: no link, no counts. Nobody joins for someone else.
    assert await t.made("viewer", "GET", "/team-sharing/me", None) == {
        "joined": False,
        "joined_at": None,
        "left_at": None,
    }
    assert problem(await t.call("viewer", "POST", mine)) == (409, "not_joined")
    tapped = await t.call("viewer", "POST", taps, {"channel": "whatsapp"})
    assert problem(tapped) == (409, "not_joined")

    joined = await t.made("viewer", "PUT", "/team-sharing/me", {"joined": True})
    assert joined["joined"]
    assert joined["joined_at"] is not None
    # Joining is for the person themselves: the owner is still out.
    assert not (await t.made("owner", "GET", "/team-sharing/me", None))["joined"]

    took = await t.made("viewer", "POST", mine, None)
    link = took["my_link"]
    assert took["team_sharers"] == 1
    assert took["my_clicks"] == 0
    same = await t.made("viewer", "POST", mine, None)
    assert same["my_link"] == link
    # The owner sees the post with no link of their own.
    assert (await t.made("owner", "GET", f"/share-packs/{pack['id']}", None))["my_link"] is None

    followed = await client.post(api_path(link["go_url"]))
    assert followed.status_code == 200
    sent = dict(parse_qsl(urlsplit(followed.json()["url"]).query))
    assert sent == {"utm_source": "staff", "utm_medium": "link", "utm_content": link["code"]}
    await client.post(api_path(link["go_url"]))
    for channel in ("whatsapp", "whatsapp", "linkedin"):
        r = await t.call("viewer", "POST", taps, {"channel": channel})
        assert r.status_code == 204, r.text
    bad = await t.call("viewer", "POST", taps, {"channel": "myspace"})
    assert bad.status_code == 422

    seen = await t.made("viewer", "GET", f"/share-packs/{pack['id']}", None)
    assert (seen["my_clicks"], seen["my_taps"], seen["team_clicks"]) == (2, 3, 2)

    # The person's link is theirs: not on the brand's links list, and not archived from it.
    assert (await t.call("marketer", "GET", "/tracked-links")).json() == []
    assert await t.made("marketer", "GET", "/tracked-links/count", None) == {"count": 0}
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        tracked = await s.scalar(select(TrackedLink.id).where(TrackedLink.code == link["code"]))
    assert tracked is not None
    hidden = await t.call("marketer", "POST", f"/tracked-links/{tracked}/archive")
    assert hidden.status_code == 404

    # Who brought in clicks: analytics readers see it; only people who took a link appear.
    board = await t.made("approver", "GET", "/team-sharing/board", None)
    assert (board["total_clicks"], board["total_taps"]) == (2, 3)
    assert [(p["clicks"], p["taps"], p["links"], p["joined"]) for p in board["people"]] == [
        (2, 3, 1, True)
    ]

    # Leaving: no new links or counts; links already shared keep working and counting.
    left = await t.made("viewer", "PUT", "/team-sharing/me", {"joined": False})
    assert not left["joined"]
    assert left["left_at"] is not None
    second = await offer(t, await approved_adaptation(t, test_db, channel="facebook"))
    assert problem(await t.call("viewer", "POST", f"/share-packs/{second['id']}/my-link")) == (
        409,
        "not_joined",
    )
    assert (await client.post(api_path(link["go_url"]))).status_code == 200
    board = await t.made("owner", "GET", "/team-sharing/board", None)
    assert [(p["clicks"], p["joined"]) for p in board["people"]] == [(3, False)]

    # A closed offer gives no new links, and its links keep working.
    await t.made("viewer", "PUT", "/team-sharing/me", {"joined": True})
    await t.made("marketer", "POST", f"/share-packs/{pack['id']}/close", None)
    assert (await t.made("viewer", "POST", mine, None))["my_link"] == link
    assert problem(await t.call("marketer", "POST", mine)) == (409, "not_joined")
    await t.made("marketer", "PUT", "/team-sharing/me", {"joined": True})
    assert problem(await t.call("marketer", "POST", mine)) == (409, "pack_closed")
    assert problem(await t.call("viewer", "POST", taps, {"channel": "x"})) == (409, "pack_closed")
    assert (await client.post(api_path(link["go_url"]))).status_code == 200

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        actions = list(
            await s.scalars(
                select(AuditEvent.action)
                .where(
                    AuditEvent.organization_id == UUID(t.org),
                    AuditEvent.action.like("share_%"),
                )
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "share_pack.created",
        "share_member.joined",
        "share_link.created",
        "share_member.left",
        "share_pack.created",
        "share_member.joined",
        "share_pack.closed",
        "share_member.joined",
    ]


@pytest.mark.integration
async def test_another_business_cannot_see_or_take_a_link_for_a_post(
    client: AsyncClient, test_db: DbHandles
) -> None:
    a = await team(client, test_db)
    b = await team(client, test_db)
    pack = await offer(a, await approved_adaptation(a, test_db))
    await b.made("viewer", "PUT", "/team-sharing/me", {"joined": True})
    for path in (f"/share-packs/{pack['id']}", f"/share-packs/{pack['id']}/my-link"):
        method = "GET" if path.endswith(pack["id"]) else "POST"
        assert (await b.call("viewer", method, path)).status_code == 404
    tapped = await b.call("viewer", "POST", f"/share-packs/{pack['id']}/taps", {"channel": "x"})
    assert tapped.status_code == 404
    closed = await b.call("marketer", "POST", f"/share-packs/{pack['id']}/close")
    assert closed.status_code == 404
    assert (await b.call("viewer", "GET", "/share-packs")).json() == []
    # B's post cannot be offered by A, through A's brand.
    b_post = await approved_adaptation(b, test_db)
    stolen = await a.call(
        "marketer", "POST", "/share-packs", {"adaptation_id": b_post["id"], "url": SITE}
    )
    assert stolen.status_code == 404
    # Joining in B says nothing about A.
    assert not (await a.made("viewer", "GET", "/team-sharing/me", None))["joined"]
