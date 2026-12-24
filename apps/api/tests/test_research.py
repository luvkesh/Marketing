"""Research sources and findings (backlog 3.1.1 and 3.1.2, PRD RES-01, P3 exit criterion 1): every
finding cites at least one source with a retrieval date, is graded no stronger than its
sources allow, inherits demo from its sources, is archived rather than deleted, and stays
inside its organization and brand."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.research.models import ResearchFinding
from tests.conftest import DbHandles
from tests.helpers import (
    add_member,
    auth,
    first_brand,
    make_client,
    new_org,
    new_sub,
    upload_document,
    user_id_of,
)
from tests.test_api_measurement import D2, calc, inr, obs, upload
from tests.test_api_measurement import source as measurement_source

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def brand(client: AsyncClient) -> dict[str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand_id = await first_brand(client, owner, org["id"])
    return {
        "owner": owner,
        "org": org["id"],
        "brand": brand_id,
        "base": f"/api/v1/orgs/{org['id']}/brands/{brand_id}/research",
    }


def reference(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "reference",
        "title": "India travel outlook 2026",
        "publisher": "Example Research",
        "url": "https://example.test/outlook",
        "retrieved_at": (datetime.now(UTC) - timedelta(days=2)).isoformat(),
        "excerpt": "Domestic air travel grew 11% year on year.",
    }
    body.update(overrides)
    return body


async def add_source(client: AsyncClient, b: dict[str, str], body: dict[str, Any]) -> str:
    made = await client.post(f"{b['base']}/sources", json=body, headers=auth(b["owner"]))
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def finding(*source_ids: str, grade: str = "C", **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "topic": "Domestic travel demand",
        "summary": "Domestic air travel is growing faster than international.",
        "relevance": "0.8",
        "evidence_grade": grade,
        "sources": [{"source_id": s, "locator": "p. 4"} for s in source_ids],
    }
    body.update(overrides)
    return body


async def test_a_finding_shows_its_sources_with_their_retrieval_dates(
    client: AsyncClient, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    doc = await upload_document(
        client, f"/api/v1/orgs/{b['org']}/brands/{b['brand']}", b["owner"], b"Fares FAQ"
    )
    ref = await add_source(client, b, reference())
    document = await add_source(client, b, {"kind": "knowledge_document", "document_id": doc["id"]})

    made = await client.post(
        f"{b['base']}/findings", json=finding(ref, document, grade="B"), headers=auth(b["owner"])
    )
    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["evidence_grade"], body["status"], body["data_realm"]) == ("B", "active", "live")
    assert [s["source"]["id"] for s in body["sources"]] == [ref, document]
    cited_ref, cited_doc = (s["source"] for s in body["sources"])
    assert (cited_ref["kind"], cited_ref["max_grade"], cited_ref["content_hash"]) == (
        "reference",
        "C",
        None,
    )
    assert (cited_doc["kind"], cited_doc["max_grade"], cited_doc["title"]) == (
        "knowledge_document",
        "B",
        "Doc",
    )
    assert cited_doc["content_hash"] == doc["sha256"]
    assert all(s["source"]["retrieved_at"] for s in body["sources"])
    assert body["sources"][0]["locator"] == "p. 4"
    # Who recorded it, so the page can say "by you" or give the person's name.
    assert (body["created_by_type"], body["created_by_id"]) == (
        "user",
        str(await user_id_of(client, b["owner"])),
    )

    read = await client.get(f"{b['base']}/findings/{body['id']}", headers=auth(b["owner"]))
    assert read.json() == body
    listed = await client.get(f"{b['base']}/findings", headers=auth(b["owner"]))
    assert [f["id"] for f in listed.json()] == [body["id"]]
    sources = await client.get(f"{b['base']}/sources", headers=auth(b["owner"]))
    assert {s["id"] for s in sources.json()} == {ref, document}


async def test_a_finding_without_a_source_is_refused(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    refused = await client.post(f"{b['base']}/findings", json=finding(), headers=auth(b["owner"]))
    assert (refused.status_code, refused.json()["code"]) == (422, "finding_needs_source")

    # The database refuses one too, whoever writes it (checked at commit).
    owner_id = await user_id_of(client, b["owner"])
    ctx = OrgContext(UUID(b["org"]), "user", owner_id, user_id=owner_id)
    with pytest.raises(IntegrityError, match="must cite at least one source"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            session.add(
                ResearchFinding(
                    organization_id=ctx.org_id,
                    brand_id=UUID(b["brand"]),
                    topic="t",
                    summary="s",
                    relevance=0,
                    evidence_grade="D",
                    status="active",
                    data_realm="live",
                    created_by_type="user",
                )
            )


async def test_the_grade_cannot_be_stronger_than_the_sources(client: AsyncClient) -> None:
    b = await brand(client)
    ref = await add_source(client, b, reference())
    too_strong = await client.post(
        f"{b['base']}/findings", json=finding(ref, grade="B"), headers=auth(b["owner"])
    )
    assert too_strong.status_code == 422
    assert too_strong.json()["code"] == "grade_above_sources"
    assert too_strong.json()["detail"] == {"best_allowed": "C"}
    for grade in ("C", "D"):
        ok = await client.post(
            f"{b['base']}/findings", json=finding(ref, grade=grade), headers=auth(b["owner"])
        )
        assert ok.status_code == 201, ok.text
    twice = await client.post(
        f"{b['base']}/findings",
        json=finding(ref, grade="C") | {"sources": [{"source_id": ref}, {"source_id": ref}]},
        headers=auth(b["owner"]),
    )
    assert twice.json()["code"] == "duplicate_source"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"url": None, "publisher": None}, "source_needs_origin"),
        (
            {"retrieved_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
            "retrieved_in_future",
        ),
        ({"retrieved_at": "2026-12-01T10:00:00"}, "validation_failed"),  # no time zone
        ({"url": "ftp://example.test/x"}, "validation_failed"),
    ],
)
async def test_a_reference_says_where_and_when_it_was_read(
    client: AsyncClient, change: dict[str, Any], code: str
) -> None:
    b = await brand(client)
    refused = await client.post(
        f"{b['base']}/sources", json=reference(**change), headers=auth(b["owner"])
    )
    assert (refused.status_code, refused.json()["code"]) == (422, code)


async def test_findings_from_demo_sources_are_demo(client: AsyncClient, test_db: DbHandles) -> None:
    b = await brand(client)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET data_realm = 'demo' WHERE id = :o"), {"o": UUID(b["org"])}
        )
    ref = await add_source(client, b, reference())
    made = await client.post(f"{b['base']}/findings", json=finding(ref), headers=auth(b["owner"]))
    assert made.json()["data_realm"] == "demo"
    assert made.json()["sources"][0]["source"]["data_realm"] == "demo"
    live = await client.get(f"{b['base']}/findings?realm=live", headers=auth(b["owner"]))
    demo = await client.get(f"{b['base']}/findings?realm=demo", headers=auth(b["owner"]))
    assert (live.json(), [f["id"] for f in demo.json()]) == ([], [made.json()["id"]])


async def test_findings_are_archived_never_deleted(client: AsyncClient, test_db: DbHandles) -> None:
    b = await brand(client)
    ref = await add_source(client, b, reference())
    made = (
        await client.post(f"{b['base']}/findings", json=finding(ref), headers=auth(b["owner"]))
    ).json()
    url = f"{b['base']}/findings/{made['id']}/archive"
    archived = await client.post(url, json={"reason": "Superseded"}, headers=auth(b["owner"]))
    assert archived.status_code == 200, archived.text
    assert (archived.json()["status"], archived.json()["archive_reason"]) == (
        "archived",
        "Superseded",
    )
    again = await client.post(url, json={"reason": "Twice"}, headers=auth(b["owner"]))
    assert (again.status_code, again.json()["code"]) == (409, "already_archived")
    active = await client.get(f"{b['base']}/findings", headers=auth(b["owner"]))
    every = await client.get(f"{b['base']}/findings?status=all", headers=auth(b["owner"]))
    assert (active.json(), len(every.json())) == ([], 1)

    owner_id = await user_id_of(client, b["owner"])
    ctx = OrgContext(UUID(b["org"]), "user", owner_id, user_id=owner_id)
    for statement in (
        "DELETE FROM research_finding",
        "DELETE FROM research_finding_source",
        "DELETE FROM research_source",
        "UPDATE research_source SET title = 'x'",
        "UPDATE research_finding_source SET quote = 'x'",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement))

    actions = await client.get(f"/api/v1/orgs/{b['org']}/audit", headers=auth(b["owner"]))
    seen = [e["action"] for e in actions.json()["items"] if e["action"].startswith("research.")]
    assert sorted(seen) == [
        "research.finding_archived",
        "research.finding_created",
        "research.source_added",
    ]


async def test_research_stays_inside_its_organization_and_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    a = await brand(client)
    b = await brand(client)
    ref = await add_source(client, a, reference())
    made = (
        await client.post(f"{a['base']}/findings", json=finding(ref), headers=auth(a["owner"]))
    ).json()

    # Another organization's owner reaches nothing of it.
    for path in (f"/findings/{made['id']}", "/findings", "/sources"):
        other = await client.get(f"{a['base']}{path}", headers=auth(b["owner"]))
        assert other.status_code in (403, 404)
    # Nor can cite its source from their own brand.
    stolen = await client.post(f"{b['base']}/findings", json=finding(ref), headers=auth(b["owner"]))
    assert (stolen.status_code, stolen.json()["code"]) == (422, "source_not_found")
    assert stolen.json()["detail"] == [ref]
    missing = await client.get(f"{b['base']}/findings/{made['id']}", headers=auth(b["owner"]))
    assert missing.status_code == 404

    # A second brand of the same organization cannot cite the first brand's source.
    second = await client.post(
        f"/api/v1/orgs/{a['org']}/brands", json={"name": "Second"}, headers=auth(a["owner"])
    )
    assert second.status_code == 201, second.text
    base2 = f"/api/v1/orgs/{a['org']}/brands/{second.json()['id']}/research"
    crossed = await client.post(f"{base2}/findings", json=finding(ref), headers=auth(a["owner"]))
    assert crossed.json()["code"] == "source_not_found"

    # Viewers read; only writers record.
    owner_id = await user_id_of(client, a["owner"])
    viewer, _ = await add_member(test_db, UUID(a["org"]), owner_id, "viewer")
    assert (await client.get(f"{a['base']}/findings", headers=auth(viewer))).status_code == 200
    denied = await client.post(f"{a['base']}/sources", json=reference(), headers=auth(viewer))
    assert denied.status_code == 403


async def test_only_a_verified_document_of_the_brand_can_be_cited(client: AsyncClient) -> None:
    a = await brand(client)
    b = await brand(client)
    doc = await upload_document(
        client, f"/api/v1/orgs/{b['org']}/brands/{b['brand']}", b["owner"], b"Elsewhere"
    )
    other = await client.post(
        f"{a['base']}/sources",
        json={"kind": "knowledge_document", "document_id": doc["id"]},
        headers=auth(a["owner"]),
    )
    assert other.status_code == 404
    pending = await client.post(
        f"/api/v1/orgs/{a['org']}/brands/{a['brand']}/knowledge/documents",
        json={"title": "T", "filename": "t.txt", "content_type": "text/plain", "size_bytes": 3},
        headers=auth(a["owner"]),
    )
    unverified = await client.post(
        f"{a['base']}/sources",
        json={"kind": "knowledge_document", "document_id": pending.json()["document"]["id"]},
        headers=auth(a["owner"]),
    )
    assert (unverified.status_code, unverified.json()["code"]) == (409, "document_not_verified")


# --- KPI calculations as sources (backlog 3.1.2) ------------------------------------------


async def calculation(client: AsyncClient, b: dict[str, str], **body: Any) -> dict[str, Any]:
    base = f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"
    return await calc(client, base, b["owner"], **body)


async def measured(client: AsyncClient, b: dict[str, str], **source_fields: Any) -> str:
    """A data source with two days of spend and clicks; returns its id."""
    base = f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"
    src = await measurement_source(client, base, b["owner"], **source_fields)
    days = [
        inr("spend", 150_000),
        obs("clicks", 100),
        inr("spend", 50_000, D2),
        obs("clicks", 300, D2),
    ]
    made = await upload(client, base, b["owner"], src["id"], days)
    assert made.status_code == 201, made.text
    return str(src["id"])


async def test_a_measured_kpi_is_primary_evidence(client: AsyncClient) -> None:
    b = await brand(client)
    await measured(client, b)
    value = await calculation(client, b, kpi="cpc")
    assert (value["status"], value["classification"]) == ("ok", "calculated")
    made = await client.post(
        f"{b['base']}/sources",
        json={"kind": "metric_calculation", "calculation_id": value["calculation_id"]},
        headers=auth(b["owner"]),
    )
    assert made.status_code == 201, made.text
    src = made.json()
    assert (src["kind"], src["max_grade"], src["data_realm"], src["publisher"]) == (
        "metric_calculation",
        "A",
        "live",
        "Measurement",
    )
    assert src["metric_calculation_id"] == value["calculation_id"]
    assert src["title"].endswith("2026-11-01 to 2026-11-02")
    assert len(src["content_hash"]) == 64
    graded = await client.post(
        f"{b['base']}/findings", json=finding(src["id"], grade="A"), headers=auth(b["owner"])
    )
    assert graded.status_code == 201, graded.text


async def test_an_unavailable_value_is_no_evidence(client: AsyncClient) -> None:
    b = await brand(client)
    value = await calculation(client, b, kpi="cpc")  # no data at all
    assert value["status"] == "unavailable"
    refused = await client.post(
        f"{b['base']}/sources",
        json={"kind": "metric_calculation", "calculation_id": value["calculation_id"]},
        headers=auth(b["owner"]),
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "calculation_unavailable")


async def test_a_provisional_value_supports_at_most_b(client: AsyncClient) -> None:
    b = await brand(client)
    base = f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"
    src = await measurement_source(client, base, b["owner"], settlement_days=3)
    yesterday = date.today() - timedelta(days=1)
    await upload(client, base, b["owner"], src["id"], [obs("sessions", 10, yesterday)])
    value = await calculation(
        client, b, kpi="sessions", period_start=str(yesterday), period_end=str(yesterday)
    )
    assert value["provisional"] is True
    made = await client.post(
        f"{b['base']}/sources",
        json={"kind": "metric_calculation", "calculation_id": value["calculation_id"]},
        headers=auth(b["owner"]),
    )
    assert made.json()["max_grade"] == "B"
    too_strong = await client.post(
        f"{b['base']}/findings",
        json=finding(made.json()["id"], grade="A"),
        headers=auth(b["owner"]),
    )
    assert too_strong.json()["detail"] == {"best_allowed": "B"}


async def test_a_demo_metric_makes_the_finding_demo(client: AsyncClient) -> None:
    b = await brand(client)
    await measured(client, b, kind="simulated", name="Simulator")
    value = await calculation(client, b, kpi="cpc", realm="demo")
    assert value["data_realm"] == "demo"
    metric = await add_source(
        client, b, {"kind": "metric_calculation", "calculation_id": value["calculation_id"]}
    )
    ref = await add_source(client, b, reference())
    made = await client.post(
        f"{b['base']}/findings", json=finding(ref, metric, grade="A"), headers=auth(b["owner"])
    )
    assert made.status_code == 201, made.text
    assert made.json()["data_realm"] == "demo"
    assert [s["source"]["data_realm"] for s in made.json()["sources"]] == ["live", "demo"]


async def test_another_brands_calculation_cannot_be_cited(client: AsyncClient) -> None:
    a = await brand(client)
    b = await brand(client)
    await measured(client, b)
    value = await calculation(client, b, kpi="cpc")
    refused = await client.post(
        f"{a['base']}/sources",
        json={"kind": "metric_calculation", "calculation_id": value["calculation_id"]},
        headers=auth(a["owner"]),
    )
    assert refused.status_code == 404
