"""Search Console query reports (backlog 3.1.6, part 2; AC: numbers come from measurement,
never from the model): a brand's search terms, per-query totals computed in code with the
branded split, and research citing a report as a source the agents can read."""

import json
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.agents.context import LABELS
from mos.audit.models import AuditEvent
from mos.connectors.sdk import SyncResult, SyncWindow
from mos.connectors.search_console import parse
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement import search_queries
from mos.measurement import service as measurement
from mos.measurement.models import SearchQueryReport
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_research import brand, finding
from tests.test_research_agent import about, read

pytestmark = pytest.mark.integration

START = date(2026, 10, 1)
# Search Console answers per day: query, clicks, impressions, average position.
DAYS: dict[date, list[tuple[str, int, int, float]]] = {
    START: [
        ("cheap flights delhi to goa", 30, 600, 4.0),
        ("aertrip.com login", 20, 50, 1.0),
        ("aertrips deals", 2, 40, 6.0),
    ],
    START + timedelta(days=1): [
        ("cheap flights delhi to goa", 10, 400, 6.5),
        ("AerTrip hotels", 5, 20, 1.5),
    ],
    START + timedelta(days=2): [("goa monsoon packages", 0, 90, 12.0)],
}
PERIOD = {"period_start": "2026-10-01", "period_end": "2026-10-03"}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def answers(days: dict[date, list[tuple[str, int, int, float]]]) -> bytes:
    start, end = min(days), max(days)
    every = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    return json.dumps(
        {
            "platform": "search_console",
            "resource": "search_queries",
            "window": {"start": start.isoformat(), "end": end.isoformat()},
            "days": [
                {
                    "date": d.isoformat(),
                    "request": {},
                    "response": {
                        "rows": [
                            {"keys": [q], "clicks": c, "impressions": i, "position": p}
                            for q, c, i, p in days.get(d, [])
                        ]
                    },
                }
                for d in every
            ],
        }
    ).encode()


async def synced(
    test_db: DbHandles,
    store: S3ObjectStore,
    b: dict[str, str],
    days: dict[date, list[tuple[str, int, int, float]]] = DAYS,
    account: str = "sc-domain:example.com",
) -> str:
    """Query rows stored exactly as a Search Console sync stores them."""
    ctx = OrgContext(UUID(b["org"]), "system", None)
    raw = answers(days)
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
            resource="search_queries",
            window=SyncWindow(min(days), max(days)),
            result=SyncResult(raw, "application/json", tuple(parse(raw, "organic_search"))),
        )
        return str(source.id)


def measurement_base(b: dict[str, str]) -> str:
    return f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/measurement"


async def term(client: AsyncClient, b: dict[str, str], text: str, status: int = 201) -> Any:
    r = await client.post(
        f"{measurement_base(b)}/search-terms", json={"term": text}, headers=auth(b["owner"])
    )
    assert r.status_code == status, r.text
    return r.json()


async def report(
    client: AsyncClient, b: dict[str, str], status: int = 201, **body: Any
) -> dict[str, Any]:
    r = await client.post(
        f"{measurement_base(b)}/search-query-reports",
        json={**PERIOD, **body},
        headers=auth(b["owner"]),
    )
    assert r.status_code == status, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_search_terms_are_kept_normalized_once_and_archived(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    made = await term(client, b, "  AerTrip ")
    assert made["term"] == "aertrip"
    assert (await term(client, b, "AERTRIP", 409))["code"] == "term_exists"
    assert (await term(client, b, "  x  ", 422))["code"] == "invalid_term"
    await term(client, b, "aer   trip")

    base, owner = measurement_base(b), auth(b["owner"])
    listed = (await client.get(f"{base}/search-terms", headers=owner)).json()
    assert [t["term"] for t in listed] == ["aer trip", "aertrip"]
    removed = await client.post(f"{base}/search-terms/{made['id']}/archive", headers=owner)
    assert removed.status_code == 200, removed.text
    assert removed.json()["archived_at"] is not None
    again = await client.post(f"{base}/search-terms/{made['id']}/archive", headers=owner)
    assert again.json()["code"] == "term_archived"
    listed = (await client.get(f"{base}/search-terms", headers=owner)).json()
    assert [t["term"] for t in listed] == ["aer trip"]
    # An archived term can be added again.
    await term(client, b, "aertrip")

    # Terms are measurement settings: a marketer reads them but cannot change them.
    owner_id = await user_id_of(client, b["owner"])
    marketer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "marketer")
    assert (await client.get(f"{base}/search-terms", headers=auth(marketer))).status_code == 200
    refused = await client.post(
        f"{base}/search-terms", json={"term": "aertrip hotels"}, headers=auth(marketer)
    )
    assert refused.status_code == 403

    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        actions = list(
            await s.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("measurement.search_term.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "measurement.search_term.added",
        "measurement.search_term.added",
        "measurement.search_term.archived",
        "measurement.search_term.added",
    ]


async def test_a_report_sums_each_query_and_splits_branded_by_whole_words(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    source = await synced(test_db, s3_store, b)
    await term(client, b, "AerTrip")

    made = await report(client, b)
    assert made["terms"] == ["aertrip"]
    assert [(r["query"], r["clicks"], r["impressions"], r["days"]) for r in made["rows"]] == [
        ("cheap flights delhi to goa", 40, 1000, 2),
        ("aertrip.com login", 20, 50, 1),
        ("AerTrip hotels", 5, 20, 1),
        ("aertrips deals", 2, 40, 1),
        ("goa monsoon packages", 0, 90, 1),
    ]
    goa = made["rows"][0]
    # Ratio of sums: 40 / 1000, and (4.0 * 600 + 6.5 * 400) / 1000.
    assert (goa["ctr"], goa["position"], goa["branded"]) == ("4.00", "5.0", False)
    # "aertrip" as whole words, after case folding; "aertrips" is another word.
    assert [r["branded"] for r in made["rows"]] == [False, True, True, False, False]
    assert made["totals"] == {
        "all": {
            "queries": 5,
            "clicks": 67,
            "impressions": 1200,
            "ctr": "5.58",
            "position": "5.3",
        },
        "branded": {
            "queries": 2,
            "clicks": 25,
            "impressions": 70,
            "ctr": "35.71",
            "position": "1.1",
        },
        "non_branded": {
            "queries": 3,
            "clicks": 42,
            "impressions": 1130,
            "ctr": "3.72",
            "position": "5.6",
        },
    }
    assert (made["days_with_data"], made["source_ids"], made["provisional"]) == (3, [source], False)
    assert any("lower than the property" in n for n in made["notes"])

    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        stored = await s.get(SearchQueryReport, UUID(made["id"]))
        assert stored is not None
        assert made["content_hash"] == search_queries.content_hash(stored)

    base, owner = measurement_base(b), auth(b["owner"])
    got = (await client.get(f"{base}/search-query-reports/{made['id']}", headers=owner)).json()
    assert got == made
    (summary,) = (await client.get(f"{base}/search-query-reports", headers=owner)).json()
    assert summary["id"] == made["id"]
    assert "rows" not in summary

    # Demo numbers never mix into live ones, and there are none here.
    assert (await report(client, b, 409, realm="demo"))["code"] == "no_query_data"
    assert (await report(client, b, 422, period_end="2026-09-01"))["code"] == "validation_failed"
    too_long = await report(client, b, 422, period_end="2027-10-03")
    assert too_long["code"] == "period_too_long"


async def test_without_terms_the_branded_split_is_unavailable(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    await synced(test_db, s3_store, b)
    made = await report(client, b)
    assert made["totals"]["branded"] is None
    assert made["totals"]["non_branded"] is None
    assert {r["branded"] for r in made["rows"]} == {None}
    assert search_queries.NO_TERMS in made["notes"]


async def test_two_sources_reporting_the_same_queries_need_a_choice(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    domain = await synced(test_db, s3_store, b)
    await synced(test_db, s3_store, b, account="https://www.example.com/")
    assert (await report(client, b, 409))["code"] == "ambiguous_sources"
    chosen = await report(client, b, data_source_id=domain)
    assert (chosen["source_ids"], chosen["data_source_id"]) == ([domain], domain)
    assert chosen["totals"]["all"]["clicks"] == 67


async def test_a_recent_report_is_provisional(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    yesterday = date.today() - timedelta(days=1)
    await synced(test_db, s3_store, b, {yesterday: [("goa trip", 3, 30, 2.0)]})
    made = await report(
        client, b, period_start=yesterday.isoformat(), period_end=yesterday.isoformat()
    )
    assert made["provisional"] is True
    assert any(n.startswith("Provisional") for n in made["notes"])

    research = f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/research"
    cited = await client.post(
        f"{research}/sources",
        json={"kind": "search_query_report", "report_id": made["id"]},
        headers=auth(b["owner"]),
    )
    assert cited.status_code == 201, cited.text
    # Numbers the platform may still revise support at most B.
    assert cited.json()["max_grade"] == "B"


async def test_research_cites_a_report_and_agents_read_it_as_untrusted_text(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    await synced(test_db, s3_store, b)
    await term(client, b, "aertrip")
    made = await report(client, b)

    owner = auth(b["owner"])
    added = await client.post(
        f"{b['base']}/sources",
        json={"kind": "search_query_report", "report_id": made["id"], "excerpt": "Top queries"},
        headers=owner,
    )
    assert added.status_code == 201, added.text
    source = added.json()
    assert (source["kind"], source["title"], source["publisher"]) == (
        "search_query_report",
        "Search queries, 2026-10-01 to 2026-10-03",
        "Measurement (Search Console)",
    )
    assert (source["search_query_report_id"], source["content_hash"]) == (
        made["id"],
        made["content_hash"],
    )
    assert (source["max_grade"], source["data_realm"]) == ("A", "live")

    # Measured counts are primary evidence.
    body = finding(source["id"], grade="A", topic="Search demand for Goa")
    made_finding = await client.post(f"{b['base']}/findings", json=body, headers=owner)
    assert made_finding.status_code == 201, made_finding.text
    listed = await client.get(
        f"{b['base']}/sources", params={"kind": "search_query_report"}, headers=owner
    )
    assert [s["id"] for s in listed.json()] == [source["id"]]

    answer = await read(test_db, b, "research.source.read", source_id=source["id"])
    assert about(answer)["kind"] == "search_query_report"
    assert answer.refs == (f"source:{source['id']}",)
    # Each query is text typed by the public, so the report is given as untrusted content.
    assert f'trust="{LABELS["untrusted"]}"' in answer.text
    line = next(x for x in answer.text.splitlines() if x.startswith('{"report_id"'))
    content = json.loads(line)
    assert content["queries"][0]["query"] == "cheap flights delhi to goa"
    assert content["totals"]["non_branded"]["queries"] == 3
    assert (content["terms"], content["period"]) == (["aertrip"], ["2026-10-01", "2026-10-03"])


async def test_terms_and_reports_stay_inside_their_organization(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b, other = await brand(client), await brand(client)
    await synced(test_db, s3_store, b)
    made_term = await term(client, b, "aertrip")
    made = await report(client, b)

    theirs = auth(other["owner"])
    # Another organization's ids, through its own brand: nothing is found.
    base = measurement_base(other)
    assert (await client.get(f"{base}/search-query-reports/{made['id']}", headers=theirs)).json()[
        "code"
    ] == "not_found"
    assert (await client.get(f"{base}/search-query-reports", headers=theirs)).json() == []
    assert (await client.get(f"{base}/search-terms", headers=theirs)).json() == []
    archive = await client.post(f"{base}/search-terms/{made_term['id']}/archive", headers=theirs)
    assert archive.status_code == 404
    cite = await client.post(
        f"{other['base']}/sources",
        json={"kind": "search_query_report", "report_id": made["id"]},
        headers=theirs,
    )
    assert cite.status_code == 404
    # And through the first organization's path, the other owner has no access at all.
    elsewhere = await client.get(f"{measurement_base(b)}/search-terms", headers=theirs)
    assert elsewhere.status_code in (403, 404)


def test_branded_terms_match_whole_words_in_hindi_too() -> None:
    pattern = search_queries.brand_pattern(["जयपुर", "yatra"])
    assert pattern is not None
    # A vowel sign (ी) continues the word: जयपुरी is another word, not the brand.
    assert not search_queries.is_branded("जयपुरी साड़ी", pattern)
    assert search_queries.is_branded("जयपुर होटल", pattern)
    assert search_queries.is_branded("होटल जयपुर।", pattern)
    assert not search_queries.is_branded("yatras", pattern)
    assert search_queries.is_branded("Jaipur Yatra tours", pattern)
