"""Competitor watch (backlog EG.1): a person watches a competitor's page, Instagram account
or a pasted ad; readings find prices and changes in code; a live page waits for its
research capture (robots.txt first); another organization sees nothing."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.audit.models import AuditEvent
from mos.competitors import changes
from mos.competitors import service as competitor_watch
from mos.competitors.models import CompetitorSnapshot
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.research import capture as captures
from mos.research.models import ResearchCapture, ResearchSource
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team


class FakeStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def read(self, key: str, max_bytes: int) -> bytes:
        return self.objects[key][:max_bytes]

    async def put_once(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = data


STORE = FakeStore()


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=STORE):  # type: ignore[arg-type]
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def rival(t: Team, **fields: Any) -> str:
    body = {"name": "RivalTrips", "domains": ["rivaltrips.example"], **fields}
    made = await t.made("owner", "POST", "/competitors", body)
    return str(made["id"])


def test_prices_and_changes_are_found_in_code() -> None:
    text = "Delhi to Goa from ₹4,999\nHotels from Rs. 1,250.50 a night\nUS fares $199"
    found = changes.prices(text)
    assert found == [
        {"currency": "INR", "amount_minor": 499_900, "context": "Delhi to Goa from"},
        {"currency": "INR", "amount_minor": 125_050, "context": "Hotels from"},
        {"currency": "USD", "amount_minor": 19_900, "context": "US fares"},
    ]
    before = {"prices": found, "counts": {"followers_count": 1000}, "excerpt": text}
    after_text = "Delhi to Goa from ₹5,499\nUS fares $199\nNew: free seat choice"
    after = {
        "prices": changes.prices(after_text),
        "counts": {"followers_count": 1100, "media_count": 5},
        "excerpt": after_text,
    }
    got = {f.kind: f for f in changes.compare(before, after)}
    assert got["price_up"].detail == {
        "before": 499_900,
        "after": 549_900,
        "currency": "INR",
        "percent": 10.0,
        "context": "Delhi to Goa from",
    }
    # t3-5: money as the app shows it, the page's own words.
    assert got["price_up"].summary == "Price up: Delhi to Goa from ₹4,999.00 → ₹5,499.00"
    assert got["price_gone"].key == "INR:hotels from"
    assert got["price_gone"].summary == "Price gone: Hotels from ₹1,250.50"
    assert got["text_changed"].detail["added"] == ["New: free seat choice"]
    assert got["text_changed"].summary == "Page changed: 1 new line, 1 gone"  # t3-8
    # A reading kept before the words kept their case matches the same price.
    older = {**before, "prices": [{**p, "context": p["context"].lower()} for p in found]}
    assert "price_new" not in {f.kind for f in changes.compare(older, after)}
    lakh = changes.compare(
        {"prices": [{"currency": "INR", "amount_minor": 12_500_000, "context": "Tour"}],
         "counts": {}, "excerpt": ""},
        {"prices": [{"currency": "INR", "amount_minor": 99_00, "context": "tour"}],
         "counts": {}, "excerpt": "Only new"},
    )  # fmt: skip
    assert [f.summary for f in lakh] == [
        "Price down: tour ₹1,25,000.00 → ₹99.00",
        "Page changed: 1 new line",
    ]
    assert got["followers_moved"].detail["percent"] == 10.0
    assert "new_posts" not in got  # no media count before: missing is not zero
    assert changes.compare(None, after) == []


def test_prices_are_read_in_each_currency_s_own_decimals_and_signs() -> None:
    def one(text: str, prefer: str | None = None) -> tuple[str, int]:
        (found,) = changes.prices(text, prefer)
        return found["currency"], found["amount_minor"]

    assert one("Preis ab €1.234,56") == ("EUR", 123_456)
    assert one("Tokyo tour from ¥15,000") == ("JPY", 15_000)
    assert one("AED 1,299") == ("AED", 129_900)
    assert one("KWD 12.345") == ("KWD", 12_345)
    assert one("Goa from 4,999/-") == ("INR", 499_900)
    # A dollar sign alone is USD unless something says which dollar.
    assert one("from $80") == ("USD", 8_000)
    assert one("from $80", "SGD") == ("SGD", 8_000)
    # Shown the currency's way, never through a float.
    before = {"prices": changes.prices("Tokyo ¥15,000"), "counts": {}, "excerpt": ""}
    after = {"prices": changes.prices("Tokyo ¥16,500"), "counts": {}, "excerpt": ""}
    (up,) = changes.compare(before, after)
    assert up.summary == "Price up: Tokyo ¥15,000 → ¥16,500"


@pytest.mark.integration
async def test_a_demo_page_is_read_and_its_changes_found(t: Team, test_db: DbHandles) -> None:
    cid = await rival(t)
    body = {"competitor_id": cid, "kind": "page", "realm": "demo"}
    r = await t.call(
        "marketer", "POST", "/competitor-watches", {**body, "target": "https://other.example/x"}
    )
    assert (r.status_code, r.json()["code"]) == (422, "not_competitor_domain")
    r = await t.call("viewer", "POST", "/competitor-watches", {**body, "target": "https://x"})
    assert r.status_code == 403
    w = await t.made(
        "marketer",
        "POST",
        "/competitor-watches",
        {**body, "target": "https://deals.rivaltrips.example/goa", "label": "Goa deals"},
    )
    again = await t.call(
        "marketer",
        "POST",
        "/competitor-watches",
        {**body, "target": "https://deals.rivaltrips.example/goa"},
    )
    assert (again.status_code, again.json()["code"]) == (409, "already_watched")

    seen: list[str] = []
    for _ in range(4):
        out = await t.made("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
        assert out["snapshot"]["status"] == "read"
        assert out["snapshot"]["prices"][0]["currency"] == "INR"
        seen += [c["kind"] for c in out["changes"]]
    # The twin's price moves on the fourth read, and a new line appears with it.
    assert "price_up" in seen or "price_down" in seen
    assert "text_changed" in seen
    listed = (await t.call("viewer", "GET", "/competitor-changes?status=new")).json()
    assert {c["kind"] for c in listed} == set(seen)
    first = listed[0]
    assert first["before_snapshot_id"] is not None

    kept = await t.made(
        "marketer", "POST", f"/competitor-changes/{first['id']}/decision", {"status": "kept"}
    )
    assert kept["status"] == "kept"
    r = await t.call(
        "marketer", "POST", f"/competitor-changes/{first['id']}/decision", {"status": "dismissed"}
    )
    assert (r.status_code, r.json()["code"]) == (409, "already_decided")
    snaps = (await t.call("viewer", "GET", f"/competitor-watches/{w['id']}/snapshots")).json()
    assert len(snaps) == 4

    paused = await t.made(
        "marketer", "PATCH", f"/competitor-watches/{w['id']}", {"status": "paused"}
    )
    assert paused["status"] == "paused"
    r = await t.call("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
    assert (r.status_code, r.json()["code"]) == (409, "watch_paused")

    org = UUID(t.org)
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("competitor.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert "competitor.watch.added" in actions
    assert actions.count("competitor.read") == 4
    assert "competitor.change.kept" in actions


@pytest.mark.integration
async def test_instagram_and_pasted_ads(t: Team) -> None:
    cid = await rival(t)
    r = await t.call(
        "marketer",
        "POST",
        "/competitor-watches",
        {"competitor_id": cid, "kind": "instagram", "target": "@rivaltrips"},
    )
    assert (r.status_code, r.json()["code"]) == (422, "no_read_connector")  # live needs the account
    ig = await t.made(
        "marketer",
        "POST",
        "/competitor-watches",
        {"competitor_id": cid, "kind": "instagram", "target": "@RivalTrips", "realm": "demo"},
    )
    assert ig["target"] == "rivaltrips"
    kinds: list[str] = []
    for _ in range(3):
        out = await t.made("marketer", "POST", f"/competitor-watches/{ig['id']}/check", None)
        assert set(out["snapshot"]["counts"]) == {"followers_count", "media_count"}
        kinds += [c["kind"] for c in out["changes"]]
    assert "new_posts" in kinds
    assert "followers_moved" in kinds

    hidden = await t.made(
        "marketer",
        "POST",
        "/competitor-watches",
        {"competitor_id": cid, "kind": "instagram", "target": "rival_private", "realm": "demo"},
    )
    out = await t.made("marketer", "POST", f"/competitor-watches/{hidden['id']}/check", None)
    assert out["snapshot"]["status"] == "failed"
    assert out["snapshot"]["counts"] == {}

    r = await t.call(
        "marketer",
        "POST",
        "/competitor-watches",
        {"competitor_id": cid, "kind": "ad_link", "target": "https://rivaltrips.example/ad"},
    )
    assert (r.status_code, r.json()["code"]) == (422, "not_ad_library")
    # t3-10: a path that only starts like the library's, or the library's search page.
    for wrong in (
        "https://www.facebook.com/ads/libraryXYZ/evil",
        "https://adstransparency.google.com/?region=IN",
        "https://adstransparency.google.com/anything",
    ):
        body = {"competitor_id": cid, "kind": "ad_link", "target": wrong}
        r = await t.call("marketer", "POST", "/competitor-watches", body)
        assert (r.status_code, r.json()["code"]) == (422, "not_ad_library"), wrong
    google = await t.made(
        "marketer",
        "POST",
        "/competitor-watches",
        {
            "competitor_id": cid,
            "kind": "ad_link",
            "target": "https://adstransparency.google.com/advertiser/AR123/creative/CR456?region=IN",
        },
    )
    assert google["kind"] == "ad_link"
    ad = await t.made(
        "marketer",
        "POST",
        "/competitor-watches",
        {
            "competitor_id": cid,
            "kind": "ad_link",
            "target": "https://www.facebook.com/ads/library/?id=123456",
            "label": "Winter sale ad",
        },
    )
    found = (await t.call("viewer", "GET", f"/competitor-changes?watch_id={ad['id']}")).json()
    assert [(c["kind"], c["summary"]) for c in found] == [("new_ad", "New ad: Winter sale ad")]
    r = await t.call("marketer", "POST", f"/competitor-watches/{ad['id']}/check", None)
    assert (r.status_code, r.json()["code"]) == (409, "nothing_to_read")


@pytest.mark.integration
async def test_a_live_page_waits_for_its_capture(t: Team, test_db: DbHandles) -> None:
    cid = await rival(t)
    w = await t.made(
        "marketer",
        "POST",
        "/competitor-watches",
        {"competitor_id": cid, "kind": "page", "target": "https://rivaltrips.example/deals"},
    )
    out = await t.made("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
    snap = out["snapshot"]
    assert snap["status"] == "reading"
    assert snap["capture_id"]
    r = await t.call("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
    assert (r.status_code, r.json()["code"]) == (409, "reading")

    # The worker captured it (robots.txt allowed it); the next check finishes the reading.
    org, brand = UUID(t.org), UUID(t.brand)
    key = f"org/{org}/brand/{brand}/research/captures/{snap['capture_id']}/text.txt"
    await STORE.put_once(key, "Goa from ₹3,999".encode(), "text/plain")
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        source = ResearchSource(
            id=uuid7(), organization_id=org, brand_id=brand, kind="web_page", title="Deals",
            url="https://rivaltrips.example/deals", publisher="rivaltrips.example",
            retrieved_at=datetime.now(UTC), content_hash="b" * 64,
            snapshot_storage_key=key + ".html", text_storage_key=key, max_grade="C",
            data_realm="live", created_by_type="user",
        )  # fmt: skip
        session.add(source)
        await session.flush()
        cap = await session.get(ResearchCapture, UUID(snap["capture_id"]))
        assert cap is not None
        cap.status, cap.source_id, cap.finished_at = "captured", source.id, datetime.now(UTC)
    done = await t.made("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
    assert done["snapshot"]["id"] == snap["id"]
    assert done["snapshot"]["status"] == "read"
    assert done["snapshot"]["prices"] == [
        {"currency": "INR", "amount_minor": 399_900, "context": "Goa from"}
    ]
    # Reading again the same day is refused.
    r = await t.call("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
    assert (r.status_code, r.json()["code"]) == (409, "read_recently")


@pytest.mark.integration
async def test_a_failed_capture_finishes_its_reading_at_once(t: Team, test_db: DbHandles) -> None:
    """The capture's worker settles the reading when the capture ends: a page that could
    not be reached says so without anyone pressing Check now (it said "Being read")."""
    cid = await rival(t)
    w = await t.made(
        "marketer",
        "POST",
        "/competitor-watches",
        {"competitor_id": cid, "kind": "page", "target": "https://rivaltrips.example/offers"},
    )
    snap = (await t.made("marketer", "POST", f"/competitor-watches/{w['id']}/check", None))[
        "snapshot"
    ]
    assert snap["status"] == "reading"
    org, capture_id = UUID(t.org), UUID(snap["capture_id"])
    await captures.fail(test_db.app_maker, org, capture_id, "unreachable")
    found = await competitor_watch.settle_capture(test_db.app_maker, STORE, org, capture_id)  # type: ignore[arg-type]
    assert found == 0
    listed = (
        await t.call("marketer", "GET", f"/competitor-watches/{w['id']}/snapshots", None)
    ).json()
    assert [(s["id"], s["status"], s["reason"]) for s in listed] == [
        (snap["id"], "failed", "unreachable")
    ]
    # A capture no watch asked for, or one settled already, changes nothing.
    again = await competitor_watch.settle_capture(test_db.app_maker, STORE, org, capture_id)  # type: ignore[arg-type]
    assert again == 0
    assert await competitor_watch.settle_capture(test_db.app_maker, STORE, org, uuid7()) == 0  # type: ignore[arg-type]

    # t3-2: nothing was read, so the once-a-day limit does not start; a short wait does.
    watch = (await t.call("viewer", "GET", "/competitor-watches")).json()
    assert next(x for x in watch if x["id"] == w["id"])["last_read_at"] is None
    r = await t.call("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
    assert (r.status_code, r.json()["code"]) == (409, "read_failed_recently")
    assert "try again in" in r.json()["title"]
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await session.execute(
            update(CompetitorSnapshot)
            .where(CompetitorSnapshot.id == UUID(snap["id"]))
            .values(updated_at=datetime.now(UTC) - timedelta(minutes=16))
        )
    out = await t.made("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
    assert out["snapshot"]["status"] == "reading"


@pytest.mark.integration
async def test_another_organization_sees_no_watch(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    cid = await rival(t)
    w = await t.made(
        "marketer",
        "POST",
        "/competitor-watches",
        {
            "competitor_id": cid,
            "kind": "page",
            "target": "https://rivaltrips.example/",
            "realm": "demo",
        },
    )
    await t.made("marketer", "POST", f"/competitor-watches/{w['id']}/check", None)
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/competitor-watches")).json() == []
    assert (await other.call("viewer", "GET", "/competitor-changes")).json() == []
    for method, path in (
        ("GET", f"/competitor-watches/{w['id']}"),
        ("POST", f"/competitor-watches/{w['id']}/check"),
        ("GET", f"/competitor-watches/{w['id']}/snapshots"),
    ):
        r = await other.call("marketer", method, path)
        assert r.status_code == 404
    # Another organization's competitor cannot be watched.
    r = await other.call(
        "marketer",
        "POST",
        "/competitor-watches",
        {"competitor_id": cid, "kind": "page", "target": "https://rivaltrips.example/"},
    )
    assert r.status_code == 404
