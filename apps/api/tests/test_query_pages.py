"""Cannibalization and gaps (backlog 6.10.3; AC: each names its queries and pages): queries
two of the site's pages compete for, and queries with impressions but no fitting page,
computed in code from the stored Search Console rows per query and page, kept once per
window, and made into cited ``overlap`` and ``gap`` opportunities. A pair not listed on a
day is never counted as zero."""

import json
from collections.abc import AsyncIterator
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.connectors.sdk import SyncResult, SyncWindow
from mos.connectors.search_console import parse
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement import query_overlaps
from mos.measurement import service as measurement
from mos.research import query_pages
from mos.research.models import QueryPageSignal, ResearchSource
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_research import brand
from tests.test_search_query_reports import term

pytestmark = pytest.mark.integration

START = date(2026, 10, 1)
DAYS = 28
SITE = "https://www.example.com"
GOA, DEALS, FLIGHTS = f"{SITE}/goa", f"{SITE}/deals", f"{SITE}/flights"
Row = tuple[str, str, int, int, float]


def day_rows(n: int) -> list[Row]:
    """Query, page, clicks, impressions, position for day ``n`` of the window."""
    rows: list[Row] = [
        # Two pages share the impressions in the first 10 results: they compete.
        ("goa packages", GOA, 1, 10, 4.0),
        ("goa packages", DEALS, 0, 5, 8.0),
        # Impressions, but every page is past the first 20 results: a gap.
        ("kerala houseboat", GOA, 0, 8, 35.0),
        ("kerala houseboat", DEALS, 0, 2, 40.0),
        # One page has almost all of it: neither.
        ("delhi flights", FLIGHTS, 3, 20, 2.0),
        ("delhi flights", DEALS, 0, 1, 30.0),
        # The brand's own search: left out once it has the term.
        ("aertrip deals", DEALS, 2, 10, 1.0),
        ("aertrip deals", GOA, 1, 10, 3.0),
        # Too few impressions to judge.
        ("rare query", GOA, 0, 1, 12.0),
    ]
    # Listed on alternate days: totals are of the listed days only, never zeros.
    rows.append(("monsoon goa", GOA if n % 2 else DEALS, 1, 10, 5.0))
    return rows


def answers(start: date, days: int) -> bytes:
    every = [start + timedelta(days=n) for n in range(days)]
    return json.dumps(
        {
            "platform": "search_console",
            "resource": "search_query_pages",
            "window": {"start": every[0].isoformat(), "end": every[-1].isoformat()},
            "days": [
                {
                    "date": d.isoformat(),
                    "request": {},
                    "response": {
                        "rows": [
                            {"keys": [q, pg], "clicks": c, "impressions": i, "position": p}
                            for q, pg, c, i, p in day_rows(n)
                        ]
                    },
                }
                for n, d in enumerate(every)
            ],
        }
    ).encode()


def system(b: dict[str, str]) -> OrgContext:
    return OrgContext(UUID(b["org"]), "system", None)


async def query_page_rows(
    test_db: DbHandles,
    store: S3ObjectStore,
    b: dict[str, str],
    days: int = DAYS,
    account: str = "sc-domain:example.com",
) -> str:
    """Rows per query and page exactly as a Search Console sync stores them."""
    ctx = system(b)
    raw = answers(START, days)
    async with tenant_session(ctx, test_db.app_maker) as s:
        source = await measurement.create_connector_source(
            s,
            ctx,
            UUID(b["brand"]),
            kind="search_console",
            connector="search_console",
            name=f"{account} (search_console)",
            channel="organic_search",
            account_ref=account,
            realm="live",
            settlement_days=4,
        )
        await measurement.ingest_connector_sync(
            s,
            ctx,
            store,
            source,
            resource="search_query_pages",
            window=SyncWindow(START, START + timedelta(days=days - 1)),
            result=SyncResult(raw, "application/json", tuple(parse(raw, "organic_search"))),
        )
        return str(source.id)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def base(b: dict[str, str]) -> str:
    return f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"


async def detect(
    client: AsyncClient, b: dict[str, str], status: int = 200, **body: Any
) -> dict[str, Any]:
    r = await client.post(f"{base(b)}/query-pages/detect", json=body, headers=auth(b["owner"]))
    assert r.status_code == status, r.text
    out: dict[str, Any] = r.json()
    return out


def by_kpi(values: list[dict[str, Any]]) -> dict[str, str | None]:
    return {v["kpi"]: v["value"] for v in values}


async def test_competing_pages_and_gaps_name_their_queries_and_pages(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    assert (await detect(client, b, 409))["code"] == "no_query_page_data"
    source = await query_page_rows(test_db, s3_store, b)
    await term(client, b, "aertrip")

    found = await detect(client, b)
    (compared,) = found["sources"]
    assert compared["data_source_id"] == source
    assert (compared["window_start"], compared["window_end"]) == ("2026-10-01", "2026-10-28")
    # goa, kerala, delhi and monsoon; not the branded or rare query.
    assert compared["considered"] == 4
    assert found["notes"] == [query_overlaps.LISTED_ONLY]
    assert [(q["query"], q["kind"]) for q in found["created"]] == [
        ("goa packages", "overlap"),
        ("monsoon goa", "overlap"),
        ("kerala houseboat", "gap"),
    ]
    goa, monsoon, kerala = found["created"]
    assert by_kpi(goa["totals"]) == {
        "query_page_clicks": "28",
        "query_page_impressions": "420",
        "query_page_position": "5.3",
    }
    assert {v["classification"] for v in goa["totals"]} == {"measured", "calculated"}
    assert [(p["url"], p["competes"], p["share"]["value"]) for p in goa["pages"]] == [
        (GOA, True, "0.6667"),
        (DEALS, True, "0.3333"),
    ]
    first = goa["pages"][0]
    assert by_kpi(first["values"]) == {
        "query_page_clicks": "28",
        "query_page_impressions": "280",
        "query_page_position": "4.0",
    }
    assert first["days"] == DAYS
    assert goa["evidence"] == (
        "Search Console listed “goa packages” with at least 420 impressions and 28 clicks "
        f"from 2026-10-01 to 2026-10-28. 2 of the site's pages compete for it: {GOA} (280 "
        f"impressions, 67% of them, average position 4.0); {DEALS} (140 impressions, 33% of "
        "them, average position 8.0)."
    )
    # Listed on half the days each: counted over those days, not as zeros on the others.
    assert [(p["url"], p["days"]) for p in monsoon["pages"]] == [(DEALS, 14), (GOA, 14)]
    assert [(p["url"], p["competes"]) for p in kerala["pages"]] == [(GOA, False), (DEALS, False)]
    assert "no page of the site is in the first 20 results" in kerala["evidence"]

    # Kept once per window: asking again changes nothing and is not audited again.
    again = await detect(client, b)
    assert (again["created"], again["unchanged"]) == ([], 3)
    owner = auth(b["owner"])
    gaps = (await client.get(f"{base(b)}/query-pages?kind=gap", headers=owner)).json()
    assert [q["query"] for q in gaps] == ["kerala houseboat"]
    one = await client.get(f"{base(b)}/query-pages/{goa['id']}", headers=owner)
    assert one.json() == goa
    async with tenant_session(system(b), test_db.app_maker) as s:
        audits = list(
            await s.scalars(select(AuditEvent).where(AuditEvent.action == query_pages.DETECTED))
        )
        assert len(audits) == 1
        assert (audits[0].data["overlaps"], audits[0].data["gaps"]) == (2, 1)
        assert "goa packages" not in str(audits[0].data)
        changes: list[dict[str, Any]] = [{"impressions": 1}, {"query": "x"}, {"pages": []}]
        for change in changes:
            with pytest.raises(DBAPIError):
                async with s.begin_nested():
                    await s.execute(
                        update(QueryPageSignal)
                        .where(QueryPageSignal.id == UUID(goa["id"]))
                        .values(**change)
                    )
        after = await query_pages.detect_after_sync(s, system(b), UUID(b["brand"]), UUID(source))
        assert after is not None
        assert after.unchanged == 3

    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    assert (await client.get(f"{base(b)}/query-pages", headers=auth(viewer))).status_code == 200
    refused = await client.post(f"{base(b)}/query-pages/detect", json={}, headers=auth(viewer))
    assert refused.status_code == 403
    other = await brand(client)
    elsewhere = await client.get(
        f"{base(other)}/query-pages/{goa['id']}", headers=auth(other["owner"])
    )
    assert elsewhere.status_code == 404
    assert (
        await client.get(f"{base(other)}/query-pages", headers=auth(other["owner"]))
    ).json() == []


async def test_too_few_days_give_nothing(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    source = await query_page_rows(test_db, s3_store, b, days=20)
    short = await detect(client, b, 409)
    assert (short["code"], short["detail"]) == ("not_enough_days", {"days": 20, "needed": 28})
    async with tenant_session(system(b), test_db.app_maker) as s:
        assert (
            await query_pages.detect_after_sync(s, system(b), UUID(b["brand"]), UUID(source))
            is None
        )
    # Without search terms the brand's own search is not told apart, and the result says so.
    b2 = await brand(client)
    await query_page_rows(test_db, s3_store, b2)
    found = await detect(client, b2)
    assert query_overlaps.NO_TERMS in found["notes"]
    assert "aertrip deals" in [q["query"] for q in found["created"]]


async def test_a_query_becomes_one_cited_opportunity(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    await query_page_rows(test_db, s3_store, b)
    await term(client, b, "aertrip")
    goa, monsoon, kerala = (await detect(client, b))["created"]
    owner = auth(b["owner"])

    made = await client.post(
        f"{base(b)}/query-pages/{goa['id']}/opportunity",
        json={"relevance": "0.70"},
        headers=owner,
    )
    assert made.status_code == 201, made.text
    overlap = made.json()
    assert (overlap["kind"], overlap["query_page_signal_id"]) == ("overlap", goa["id"])
    assert (overlap["topic"], overlap["description"]) == (
        "Pages competing for “goa packages”",
        goa["evidence"],
    )
    assert overlap["active_finding_grades"] == ["A"]
    gap = await client.post(
        f"{base(b)}/query-pages/{kerala['id']}/opportunity",
        json={"relevance": "0.40"},
        headers=owner,
    )
    assert (gap.json()["kind"], gap.json()["topic"]) == ("gap", "A page for “kerala houseboat”")
    async with tenant_session(system(b), test_db.app_maker) as s:
        cited = await s.scalar(
            select(ResearchSource).where(ResearchSource.query_page_signal_id == UUID(goa["id"]))
        )
        assert cited is not None
        assert (cited.kind, cited.excerpt) == ("query_page_signal", goa["evidence"])
    used = await client.post(
        f"{base(b)}/query-pages/{goa['id']}/opportunity", json={"relevance": "0.5"}, headers=owner
    )
    assert used.json()["code"] == "query_used"

    dismissed = await client.post(
        f"{base(b)}/query-pages/{monsoon['id']}/dismiss",
        json={"reason": "seasonal"},
        headers=owner,
    )
    assert dismissed.json()["status"] == "dismissed"
    refused = await client.post(
        f"{base(b)}/query-pages/{monsoon['id']}/opportunity",
        json={"relevance": "0.5"},
        headers=owner,
    )
    assert refused.json()["code"] == "query_dismissed"

    # A second account reporting the same query: refused while the first is open.
    await query_page_rows(test_db, s3_store, b, account="https://www.example.com/")
    later = await detect(client, b)
    twin = next(q for q in later["created"] if q["query"] == "goa packages")
    exists = await client.post(
        f"{base(b)}/query-pages/{twin['id']}/opportunity", json={"relevance": "0.5"}, headers=owner
    )
    assert exists.status_code == 409
    assert exists.json()["detail"] == {"opportunity_id": overlap["id"]}
    assert Decimal(goa["pages"][1]["share"]["value"]) == Decimal("0.3333")
