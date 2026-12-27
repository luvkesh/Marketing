"""New pages from approved content (backlog 6.4.1): an approved blog post or landing page
whose newest creative QA passed becomes a draft new-page site change, which then runs the
change checks, is decided by another person and is published as any change. One page per
piece of content. The calendar shows each website placement's page and its state (6.4.2)."""

from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from mos.connectors.sdk import Website
from mos.connectors.simulated.website import FIELDS
from mos.core.storage import S3ObjectStore
from mos.website import from_content
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master, move
from tests.test_publications import approved_adaptation, connect
from tests.test_qa_reviews import prohibit
from tests.test_site_changes import act
from tests.test_site_publishing import public, queued, send, shown, site_at

pytestmark = pytest.mark.integration

DESCRIPTION = "Five hill stations a short train ride from the plains, and when to go."
POST = {
    "title": "Monsoon in the hills: where to go",
    "description": DESCRIPTION,
    "text": "Five hill stations are close to the plains.\nEach one is green in July.\n\n"
    "## Getting there\n\n- Train to Kalka\n- Toy train <slow> & scenic",
}
BODY = (
    "<p>Five hill stations are close to the plains.<br>Each one is green in July.</p>\n"
    "<h2>Getting there</h2>\n"
    "<ul><li>Train to Kalka</li><li>Toy train &lt;slow&gt; &amp; scenic</li></ul>"
)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
async def site(t: Team) -> dict[str, Any]:
    account = await connect(t, "simulated_wordpress", f"wp-{uuid4().hex[:8]}")
    body = {"name": "Main site", "integration_account_id": account["id"]}
    return await t.made("owner", "POST", "/sites", body)


async def content(
    t: Team, format: str = "blog_post", copy: dict[str, str] | None = None
) -> dict[str, Any]:
    """An approved website adaptation: moving it to QA runs its checks, which pass."""
    master = await approved_master(t)
    r = await adapt(t, master, channel="website", format=format, copy=copy or POST)
    assert r.status_code == 201, r.text
    a = r.json()
    assert (await move(t, "marketer", a, "in_qa")).status_code == 200
    approved = await move(t, "approver", a, "approved")
    assert approved.status_code == 200, approved.text
    out: dict[str, Any] = approved.json()
    return out


async def page_from(t: Team, site: dict[str, Any], who: str = "marketer", **body: Any) -> Any:
    return await t.call(who, "POST", f"/sites/{site['id']}/changes/from-content", body)


async def made(t: Team, site: dict[str, Any], **body: Any) -> dict[str, Any]:
    r = await page_from(t, site, **body)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def of_content(t: Team, a: dict[str, Any]) -> list[str]:
    rows = await t.call("viewer", "GET", f"/adaptations/{a['id']}/site-changes")
    assert rows.status_code == 200, rows.text
    return [r["status"] for r in rows.json()]


async def content_pages(t: Team, query: str) -> list[dict[str, Any]]:
    r = await t.call("viewer", "GET", f"/content-pages?{query}")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


def test_plain_text_becomes_escaped_paragraphs_headings_and_lists() -> None:
    assert from_content.body_html(POST["text"]) == BODY
    assert from_content.body_html("# One\n\n### Two\n\n<script>x</script>") == (
        "<h2>One</h2>\n<h3>Two</h3>\n<p>&lt;script&gt;x&lt;/script&gt;</p>"
    )
    # A list mixed with other lines stays a paragraph.
    assert from_content.body_html("Bring:\n- a coat") == "<p>Bring:<br>- a coat</p>"
    assert (
        from_content.slug_of("Monsoon in the hills: where to go")
        == "monsoon-in-the-hills-where-to-go"
    )
    assert from_content.slug_of("Caf\u00e9 \u2014 Goa\u2019s best 10") == "cafe-goas-best-10"
    assert from_content.slug_of("मानसून") == ""
    long = from_content.slug_of(" ".join(["hills"] * 40))
    assert len(long) <= 100
    assert not long.endswith("-")
    # Only the fields the CMS takes; a page gets no excerpt.
    cms = Website(kinds=("post",), paths={}, protected_kinds=(), fields=("title", "body"))
    assert set(from_content.page_fields(cms, dict(POST), "post")) == {"title", "body"}
    wordpress = Website(kinds=("page",), paths={}, protected_kinds=(), fields=FIELDS)
    assert set(from_content.page_fields(wordpress, dict(POST), "page")) == {
        "title",
        "body",
        "meta_description",
    }


async def test_an_approved_blog_post_becomes_a_new_page_checked_decided_and_published(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    post = await content(t)
    assert (await page_from(t, site, "viewer", adaptation_id=post["id"])).status_code == 403
    change = await made(t, site, adaptation_id=post["id"])
    assert (change["kind"], change["status"], change["page_kind"]) == ("new", "draft", "post")
    assert (change["slug"], change["path"]) == (
        "monsoon-in-the-hills-where-to-go",
        "/blog/monsoon-in-the-hills-where-to-go",
    )
    assert change["fields"] == {
        "title": POST["title"],
        "body": BODY,
        "meta_description": DESCRIPTION,
        "excerpt": DESCRIPTION,
    }
    assert change["adaptation_id"] == post["id"]
    assert change["data_realm"] == site["data_realm"]
    assert await of_content(t, post) == ["draft"]

    # From here it is any change: its own checks, then another person's decision.
    submitted = (await act(t, site, "marketer", change, "submit")).json()
    assert (submitted["status"], submitted["qa"]["outcome"]) == ("in_review", "passed")
    yes = {"decision": "approved"}
    approved = (await act(t, site, "approver", change, "decision", yes)).json()
    assert approved["status"] == "approved"

    # Drafting it again at the same address replaces the open change; elsewhere it is
    # refused while that one is open.
    again = await made(t, site, adaptation_id=post["id"])
    assert (await shown(t, site, change["id"]))["status"] == "superseded"
    other = await page_from(t, site, adaptation_id=post["id"], slug="hills-in-the-rain")
    assert problem(other) == (409, "already_on_site")
    assert await of_content(t, post) == ["draft", "superseded"]

    assert (await act(t, site, "marketer", again, "submit")).status_code == 200
    assert (await act(t, site, "approver", again, "decision", yes)).status_code == 200
    await queued(t, site, again)
    assert await send(t, test_db, s3_store, again["id"]) == "published"
    done = await shown(t, site, again["id"])
    assert done["url"] == f"{site['base_url']}{again['path']}"
    status, html = await public(t, ref, again["path"])
    assert status == 200
    assert "Toy train &lt;slow&gt;" in html
    # Published, the content has its page: another one is refused.
    elsewhere = await page_from(t, site, adaptation_id=post["id"], slug="hills-again")
    assert problem(elsewhere) == (409, "already_on_site")
    assert await of_content(t, post) == ["published", "superseded"]

    # The calendar entry it serves shows its page, verified (6.4.2); superseded drafts are
    # left out.
    entry = post["calendar_entry_id"]
    pages = await content_pages(t, f"calendar_entry_id={entry}")
    assert [(p["change_id"], p["status"], p["url"]) for p in pages] == [
        (again["id"], "published", done["url"])
    ]
    assert pages[0]["verified_at"] is not None
    planned = (await t.made("viewer", "GET", f"/calendar-entries/{entry}", None))["planned_at"]
    day = date.fromisoformat(planned[:10])
    window = f"calendar_from={day - timedelta(days=1)}&calendar_to={day + timedelta(days=1)}"
    listed = await content_pages(t, window)
    assert [p["calendar_entry_id"] for p in listed] == [entry]
    assert await content_pages(t, "calendar_from=2020-01-01&calendar_to=2020-01-31") == []
    half = await t.call("viewer", "GET", "/content-pages?calendar_from=2020-01-01")
    assert problem(half) == (422, "invalid_period")


async def test_only_approved_website_content_with_passing_qa_becomes_a_page(
    t: Team, site: dict[str, Any], test_db: DbHandles
) -> None:
    social = await approved_adaptation(t, test_db)
    assert problem(await page_from(t, site, adaptation_id=social["id"])) == (422, "not_a_page")
    missing = await page_from(t, site, adaptation_id=str(uuid4()))
    assert problem(missing) == (404, "not_found")

    master = await approved_master(t)
    r = await adapt(t, master, channel="website", format="landing_page", copy=POST)
    waiting = r.json()
    refused = await page_from(t, site, adaptation_id=waiting["id"])
    assert problem(refused) == (409, "adaptation_not_approved")

    # The rules change after approval and QA runs again: its newest QA failed.
    landing = await content(t, "landing_page", {**POST, "title": "Hills by toy train"})
    await prohibit(t, "toy train")
    body = {"subject_type": "channel_adaptation", "subject_id": landing["id"]}
    review = await t.call("marketer", "POST", "/qa-reviews", body)
    assert (review.status_code, review.json()["outcome"]) == (201, "failed")
    stale = await page_from(t, site, adaptation_id=landing["id"])
    assert problem(stale) == (409, "qa_not_passed")


async def test_a_landing_page_becomes_a_page_and_a_slug_can_be_given(
    t: Team, site: dict[str, Any]
) -> None:
    landing = await content(t, "landing_page")
    change = await made(t, site, adaptation_id=landing["id"], slug="monsoon")
    assert (change["page_kind"], change["path"]) == ("page", "/monsoon")
    assert "excerpt" not in change["fields"]
    # A title with no letters a web address can use needs a slug.
    hindi = await content(t, "blog_post", {**POST, "title": "मानसून में पहाड़"})
    assert problem(await page_from(t, site, adaptation_id=hindi["id"])) == (422, "slug_needed")
    as_post = await made(t, site, adaptation_id=hindi["id"], slug="monsoon-hills")
    assert as_post["path"] == "/blog/monsoon-hills"
    # The person may pick the CMS's other kind; its protected kinds stay protected.
    other = await content(t, "landing_page", {**POST, "title": "Goa in the rain"})
    as_blog = await made(t, site, adaptation_id=other["id"], page_kind="post")
    assert as_blog["path"] == "/blog/goa-in-the-rain"
    third = await content(t, "landing_page", {**POST, "title": "Kerala in the rain"})
    shop = await page_from(t, site, adaptation_id=third["id"], page_kind="product")
    assert problem(shop) == (409, "protected_zone")


async def test_pages_from_content_stay_in_their_organization(
    t: Team, site: dict[str, Any], client: AsyncClient, test_db: DbHandles
) -> None:
    post = await content(t)
    await made(t, site, adaptation_id=post["id"])
    other = await team(client, test_db)
    theirs = await other.call("owner", "GET", f"/adaptations/{post['id']}/site-changes")
    assert theirs.status_code == 200
    assert theirs.json() == []
    entry = post["calendar_entry_id"]
    their_pages = await other.call("owner", "GET", f"/content-pages?calendar_entry_id={entry}")
    assert their_pages.json() == []
    assert len(await content_pages(t, f"calendar_entry_id={entry}")) == 1
    their_site = await other.made(
        "owner",
        "POST",
        "/sites",
        {
            "name": "Their site",
            "integration_account_id": (
                await connect(other, "simulated_wordpress", f"wp-{uuid4().hex[:8]}")
            )["id"],
        },
    )
    r = await other.call(
        "marketer",
        "POST",
        f"/sites/{their_site['id']}/changes/from-content",
        {"adaptation_id": post["id"]},
    )
    assert problem(r) == (404, "not_found")
    mine = await other.call(
        "marketer",
        "POST",
        f"/sites/{site['id']}/changes/from-content",
        {"adaptation_id": post["id"]},
    )
    assert problem(mine) == (404, "not_found")
