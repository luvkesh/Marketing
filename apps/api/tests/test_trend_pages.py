"""Trend pages (backlog 6.9.2; AC: a near-duplicate of an existing page is refused with the
page it repeats): a new page drafted from content planned for a ``trend`` opportunity is
checked against the site's pages as last read, the site's position for the search, and a
daily quota, after the checks every change runs."""

import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.research.models import ResearchCapture, ResearchSiteRead, ResearchSource
from mos.website import checks
from mos.website.checks import Material, TrendFacts
from tests.conftest import DbHandles
from tests.helpers import make_client, user_id_of
from tests.test_calendar import Team, team
from tests.test_channel_adaptations import adapt, move
from tests.test_content_briefs import entry, ready
from tests.test_content_briefs import move as move_brief
from tests.test_master_content import move as move_master
from tests.test_master_content import written
from tests.test_search_query_reports import synced
from tests.test_site_changes import act
from tests.test_site_publishing import queued, send, site_at
from tests.test_trends import weeks

pytestmark = pytest.mark.integration

REPEATED = (
    "Kedarnath helicopter booking opens in spring. Book the Phata or Guptkashi helipad early, "
    "carry a photo ID and keep a day spare for the weather in the hills."
)
FRESH = (
    "Flying to Kedarnath by helicopter takes eight minutes from the valley. This guide covers "
    "which helipads run in May, what the porters charge and where to stay the night before."
)
TREND_CHECKS = {"not_near_duplicate", "not_cannibalizing", "trend_quota"}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def trend_opportunities(
    t: Team, test_db: DbHandles, store: S3ObjectStore
) -> dict[str, dict[str, Any]]:
    """The brand's trends made into opportunities, by search: kedarnath (emerging, average
    position 12.0) and goa monsoon (rising, position 8.0)."""
    await synced(test_db, store, {"org": t.org, "brand": t.brand}, weeks())
    found = await t.made("owner", "POST", "/trends/detect", {})
    out: dict[str, dict[str, Any]] = {}
    for trend in found["created"]:
        if trend["term"] in ("kedarnath helicopter booking", "goa monsoon packages"):
            path = f"/trends/{trend['id']}/opportunity"
            made = await t.made("owner", "POST", path, {"relevance": "0.9"})
            out[trend["term"].split()[0]] = {"trend": trend, "opportunity": made}
    return out


async def post_for(
    t: Team, opportunity: dict[str, Any], text: str, title: str = "Kedarnath by helicopter"
) -> dict[str, Any]:
    """An approved website blog post for a calendar entry that plans the opportunity."""
    e = await entry(t, opportunity_id=opportunity["id"])
    b = await ready(t, e, cta="Plan your trip")
    approved = await move_brief(t, "approver", b, "approved")
    assert approved.status_code == 200, approved.text
    m = await written(t, approved.json())
    assert (await move_master(t, "marketer", m, "in_qa")).status_code == 200
    assert (await move_master(t, "approver", m, "approved")).status_code == 200
    copy = {"title": title, "description": text[:150], "text": text}
    r = await adapt(t, m, channel="website", format="blog_post", copy=copy)
    assert r.status_code == 201, r.text
    assert (await move(t, "marketer", r.json(), "in_qa")).status_code == 200
    done = await move(t, "approver", r.json(), "approved")
    assert done.status_code == 200, done.text
    out: dict[str, Any] = done.json()
    return out


async def site_read(
    t: Team, test_db: DbHandles, store: S3ObjectStore, domain: str, pages: dict[str, str]
) -> None:
    """A finished read of the site with these pages' texts, as the site read stores them."""
    owner = await user_id_of(t.client, t.subs["owner"])
    now = datetime.now(UTC)
    async with tenant_session(system(t), test_db.app_maker) as s:
        read = ResearchSiteRead(
            organization_id=UUID(t.org),
            brand_id=UUID(t.brand),
            domain=domain,
            max_pages=10,
            status="read",
            sitemaps=[],
            requested_by=owner,
            finished_at=now,
        )
        s.add(read)
        await s.flush()
        for url, text in pages.items():
            digest = hashlib.sha256(text.encode()).hexdigest()
            key = f"test/{uuid4()}"
            await store.put_once(f"{key}.txt", text.encode(), "text/plain; charset=utf-8")
            await store.put_once(f"{key}.html", text.encode(), "text/html")
            source = ResearchSource(
                organization_id=UUID(t.org),
                brand_id=UUID(t.brand),
                kind="web_page",
                title=url,
                url=url,
                retrieved_at=now,
                content_hash=digest,
                snapshot_storage_key=f"{key}.html",
                text_storage_key=f"{key}.txt",
                max_grade="C",
                data_realm="live",
                created_by_type="user",
                created_by_id=owner,
            )
            s.add(source)
            await s.flush()
            s.add(
                ResearchCapture(
                    organization_id=UUID(t.org),
                    brand_id=UUID(t.brand),
                    url=url,
                    status="captured",
                    source_id=source.id,
                    site_read_id=read.id,
                    finished_at=now,
                )
            )


async def page(t: Team, site: dict[str, Any], post: dict[str, Any]) -> dict[str, Any]:
    """Drafted from the content and sent for review: its checks run."""
    change = await t.made(
        "marketer",
        "POST",
        f"/sites/{site['id']}/changes/from-content",
        {"adaptation_id": post["id"]},
    )
    r = await act(t, site, "marketer", change, "submit")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def outcomes(change: dict[str, Any]) -> dict[str, tuple[str, list[str]]]:
    """The trend checks of a change (or of a checks result)."""
    result = change.get("qa", change)
    return {
        c["check"]: (c["outcome"], [f["rule"] for f in c["findings"]])
        for c in result["checks"]
        if c["check"] in TREND_CHECKS
    }


def test_trend_checks_say_what_they_rest_on() -> None:
    text = "one two three four five six seven eight"
    assert checks.containment(checks.shingles(text), checks.shingles(text)) == Decimal(1)
    assert checks.containment(checks.shingles(text), checks.shingles("one two")) == Decimal(0)
    # 2 of the 4 phrases: half.
    half = checks.shingles("one two three four five six seven eight")
    assert checks.containment(half, checks.shingles("one two three four five six")) == Decimal(
        "0.5"
    )
    assert checks.containment(set(), half) == Decimal(0)

    def run(**facts: Any) -> dict[str, tuple[str, list[str]]]:
        trend = TrendFacts(
            **{
                "term": "kedarnath helicopter booking",
                "position": Decimal("12.0"),
                "window": "2026-10-08 to 2026-10-14",
                "pages": [],
                "recent": 0,
                **facts,
            }
        )
        material = Material(fields={"title": "Kedarnath", "body": f"<p>{FRESH}</p>"}, domain="x")
        result = checks.run(Material(**{**material.__dict__, "trend": trend}))
        return outcomes(result)

    assert {k: v[0] for k, v in run().items()} == dict.fromkeys(TREND_CHECKS, "passed")
    assert run(pages=None)["not_near_duplicate"] == (
        "failed",
        ["The site has not been read, so repeats cannot be checked"],
    )
    assert run(position=None)["not_cannibalizing"][0] == "failed"
    assert run(position=Decimal("10.0"))["not_cannibalizing"] == (
        "failed",
        [
            "The site already shows at average position 10.0 for “kedarnath helicopter "
            "booking” (2026-10-08 to 2026-10-14): update the page that ranks instead"
        ],
    )
    assert run(position=Decimal("10.1"))["not_cannibalizing"][0] == "passed"
    assert run(recent=2)["trend_quota"][0] == "passed"
    assert run(recent=3)["trend_quota"][0] == "failed"
    # Not a trend page: no trend checks.
    plain = checks.run(Material(fields={"title": "x", "body": "<p>x</p>"}, domain="x"))
    assert not TREND_CHECKS & {c["check"] for c in plain["checks"]}
    assert not any(r.startswith("trend_quota") for r in plain["registry"])


async def test_a_trend_page_is_refused_when_it_repeats_a_page_or_the_site_already_ranks(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    found = await trend_opportunities(t, test_db, s3_store)
    kedarnath = found["kedarnath"]["opportunity"]

    # Before the site was read, repeats cannot be ruled out.
    unread = await page(t, site, await post_for(t, kedarnath, REPEATED))
    assert unread["qa"]["outcome"] == "failed"
    assert outcomes(unread)["not_near_duplicate"] == (
        "failed",
        ["The site has not been read, so repeats cannot be checked"],
    )
    assert "trend_quota@1" in unread["qa"]["registry"]

    # Read: a page that says the same is named.
    copy = f"https://{site['domain']}/blog/kedarnath-guide"
    await site_read(t, test_db, s3_store, site["domain"], {copy: f"Kedarnath guide. {REPEATED}"})
    repeated = await page(t, site, await post_for(t, kedarnath, REPEATED))
    outcome, rules = outcomes(repeated)["not_near_duplicate"]
    assert outcome == "failed"
    assert rules[0].endswith(f"are on {copy}: update that page instead")
    assert {k: v[0] for k, v in outcomes(repeated).items()} == {
        "not_near_duplicate": "failed",
        "not_cannibalizing": "passed",
        "trend_quota": "passed",
    }

    # New text passes, is approved and goes live; it then counts towards the quota.
    fresh = await page(t, site, await post_for(t, kedarnath, FRESH))
    assert fresh["qa"]["outcome"] == "passed", fresh["qa"]
    yes = {"decision": "approved"}
    assert (await act(t, site, "approver", fresh, "decision", yes)).status_code == 200
    await queued(t, site, fresh)
    assert await send(t, test_db, s3_store, fresh["id"]) == "published"

    # The site already shows on the first page for goa monsoon: update that page instead.
    goa_post = await post_for(t, found["goa"]["opportunity"], "Goa in the rain.", "Goa in July")
    goa = await page(t, site, goa_post)
    assert outcomes(goa)["not_cannibalizing"] == (
        "failed",
        [
            "The site already shows at average position 8.0 for “goa monsoon packages” "
            "(2026-10-08 to 2026-10-14): update the page that ranks instead"
        ],
    )
    # The published trend page is now one of the site's pages: repeating it is refused too.
    again = await page(t, site, await post_for(t, kedarnath, FRESH, "Kedarnath helipads"))
    outcome, rules = outcomes(again)["not_near_duplicate"]
    assert outcome == "failed"
    assert fresh["path"] in rules[0]
