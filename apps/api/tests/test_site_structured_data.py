"""Structured data for new pages (backlog 6.10.4): JSON-LD built in code from the page and
the brand (Article for a blog post, BreadcrumbList, Organization), checked before the page
goes out; invalid structured data blocks the page."""

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from mos.website import structured_data
from mos.website.structured_data import PageFacts, StructuredDataError
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_site_found_at_once import publish_request
from tests.test_site_publishing import (
    NEW_PAGE,
    approved,
    public,
    queued,
    send,
    shown,
    site_at,
    wordpress,
)

SITE = "https://shop.example.com/"
FACTS = PageFacts(
    kind="post",
    url="https://shop.example.com/blog/monsoon-offers",
    title="Monsoon offers",
    description="Hill stations in the rain.",
    published_at=datetime(2026, 12, 17, 9, 30, tzinfo=UTC),
    site_url=SITE,
    brand_name="Example Travel",
)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def by_type(blocks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {b["@type"]: b for b in blocks}


def test_a_post_gets_an_article_breadcrumbs_and_its_organization() -> None:
    blocks = structured_data.build(FACTS)
    structured_data.validate(blocks, SITE)
    found = by_type(blocks)
    assert set(found) == {"Article", "BreadcrumbList", "Organization"}
    article = found["Article"]
    assert article["headline"] == "Monsoon offers"
    assert article["datePublished"] == "2026-12-17T09:30:00+00:00"
    assert article["author"] == {"@type": "Organization", "name": "Example Travel", "url": SITE}
    assert article["publisher"] == article["author"]
    trail = found["BreadcrumbList"]["itemListElement"]
    assert [(i["position"], i["name"], i["item"]) for i in trail] == [
        (1, "Home", SITE),
        (2, "Monsoon offers", FACTS.url),
    ]
    assert found["Organization"]["name"] == "Example Travel"
    # A page that is not a blog post is no Article.
    page = structured_data.build(PageFacts(**{**FACTS.__dict__, "kind": "page"}))
    assert set(by_type(page)) == {"BreadcrumbList", "Organization"}


def test_it_is_served_so_it_cannot_close_its_script_element() -> None:
    facts = PageFacts(**{**FACTS.__dict__, "title": "Goa </script><script>alert(1)"})
    text = structured_data.serialize(structured_data.build(facts))
    assert "<" not in text
    assert structured_data.parse(text)[0]["headline"] == facts.title


def _broken(change: Any) -> list[dict[str, Any]]:
    blocks = structured_data.build(FACTS)
    change(by_type(blocks))
    return blocks


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda b: b["Article"].pop("headline"), "Article.headline needs a text"),
        (lambda b: b["Article"].update(headline=" "), "Article.headline needs a text"),
        (lambda b: b["Article"].update(datePublished="2026-12-17T09:30:00"), "no time zone"),
        (lambda b: b["Article"].update(datePublished="yesterday"), "not an ISO 8601"),
        (lambda b: b["Article"].update(url="http://shop.example.com/x"), "not an HTTPS address"),
        (lambda b: b["Article"].update(url="https://elsewhere.example/x"), "on the site"),
        (lambda b: b["Article"].update(author={"@type": "Thing", "name": "x"}), "author"),
        (lambda b: b["Article"].update(rating=5), "properties we do not set"),
        (lambda b: b["BreadcrumbList"]["itemListElement"].pop(), "at least two items"),
        (
            lambda b: b["BreadcrumbList"]["itemListElement"][1].update(position=3),
            "position 3, not 2",
        ),
        (
            lambda b: b["BreadcrumbList"]["itemListElement"][0].update(position=True),
            "position True",
        ),
        (lambda b: b["BreadcrumbList"]["itemListElement"][0].pop("item"), "item 1.item"),
        (lambda b: b["Organization"].pop("url"), "Organization.url"),
        (lambda b: b["Organization"].update({"@type": "Corporation"}), "'Corporation'"),
        (lambda b: b["Organization"].update({"@context": "http://schema.org"}), "context"),
    ],
)
def test_invalid_structured_data_is_refused(change: Any, message: str) -> None:
    with pytest.raises(StructuredDataError, match=re.escape(message)):
        structured_data.validate(_broken(change), SITE)


def test_the_last_breadcrumb_may_leave_out_its_address() -> None:
    blocks = _broken(lambda b: b["BreadcrumbList"]["itemListElement"][1].pop("item"))
    structured_data.validate(blocks, SITE)
    with pytest.raises(StructuredDataError, match="no structured data"):
        structured_data.validate([], SITE)
    with pytest.raises(StructuredDataError, match="not JSON"):
        structured_data.parse("{")


def _served(body: str) -> list[dict[str, Any]]:
    found = re.search(r'<script type="application/ld\+json">(.*?)</script>', body)
    assert found is not None, body
    blocks: list[dict[str, Any]] = json.loads(found.group(1))
    return blocks


@pytest.mark.integration
async def test_a_new_post_is_served_with_its_structured_data(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    change = await approved(t, site, page_kind="post", slug="monsoon-offers", fields=NEW_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    asked = await publish_request(t, test_db, change["id"])
    status, body = await public(t, ref, "/blog/monsoon-offers")
    assert status == 200
    served = _served(body)
    assert json.loads(str(asked.payload["structured_data"])) == served
    found = by_type(served)
    queued_at = datetime.fromisoformat((await shown(t, site, change["id"]))["requested_at"])
    assert found["Article"]["datePublished"] == queued_at.isoformat(timespec="seconds")
    assert found["Article"]["url"] == f"{site['base_url']}/blog/monsoon-offers"
    assert found["Article"]["description"] == NEW_PAGE["meta_description"]
    brand = await t.made("viewer", "GET", "", None)
    assert found["Organization"]["name"] == brand["name"]
    structured_data.validate(served, site["base_url"] + "/")


@pytest.mark.integration
async def test_invalid_structured_data_blocks_the_page(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    built = structured_data.build

    def one_crumb(facts: PageFacts) -> list[dict[str, Any]]:
        blocks = built(facts)
        by_type(blocks)["BreadcrumbList"]["itemListElement"].pop()
        return blocks

    monkeypatch.setattr(structured_data, "build", one_crumb)
    change = await approved(t, site, page_kind="post", slug="monsoon-offers", fields=NEW_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "failed"
    failed = await shown(t, site, change["id"])
    assert failed["reason"] == (
        "Its structured data is not valid (BreadcrumbList needs at least two items): draft it "
        "again."
    )
    assert wordpress().sent(ref, change["id"]) == 0
    assert (await public(t, ref, "/blog/monsoon-offers"))[0] == 404
