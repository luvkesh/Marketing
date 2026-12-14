from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner, SwitchableEmbedder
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
from tests.sample_files import make_docx, make_pdf

pytestmark = pytest.mark.integration

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture
async def client(
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    scanner: ScriptedScanner,
    embedder: SwitchableEmbedder,
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner, embedder=embedder):
        yield c


async def _brand(client: AsyncClient) -> tuple[str, str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand_id = await first_brand(client, owner, org["id"])
    return owner, org["id"], f"/api/v1/orgs/{org['id']}/brands/{brand_id}"


async def _search(
    client: AsyncClient, base: str, owner: str, q: str, mode: str = "hybrid"
) -> list[dict[str, object]]:
    r = await client.get(
        f"{base}/knowledge/search", params={"q": q, "mode": mode}, headers=auth(owner)
    )
    assert r.status_code == 200, r.text
    assert r.json()["embedding_model"] == "local:hashing-v1"
    results: list[dict[str, object]] = r.json()["results"]
    return results


async def test_pdf_and_docx_are_chunked_and_searchable(client: AsyncClient) -> None:
    owner, _, base = await _brand(client)
    pdf = await upload_document(
        client,
        base,
        owner,
        make_pdf(["Kashmir houseboat stays on Dal Lake", "Visa on arrival rules"]),
        PDF,
    )
    assert (pdf["status"], pdf["chunk_count"], pdf["embedding_model"]) == (
        "ready",
        1,
        "local:hashing-v1",
    )
    await upload_document(
        client, base, owner, make_docx(["Cancellation policy", "Full refund within 24 hours"]), DOCX
    )

    hits = await _search(client, base, owner, "houseboat Dal Lake")
    assert hits[0]["document_id"] == pdf["id"]
    assert sorted(hits[0]["matched"]) == ["keyword", "semantic"]  # type: ignore[call-overload]
    assert (hits[0]["page_start"], hits[0]["page_end"]) == (1, 2)
    assert hits[0]["trust"] == "internal"

    keyword = await _search(client, base, owner, "refund", mode="keyword")
    assert [h["document_title"] for h in keyword] == ["Doc"]
    assert keyword[0]["similarity"] is None
    semantic = await _search(client, base, owner, "full refund", mode="semantic")
    assert semantic[0]["matched"] == ["semantic"]
    assert isinstance(semantic[0]["similarity"], float)
    assert await _search(client, base, owner, "zzzz qqqq") == []


async def test_hindi_keyword_search(client: AsyncClient) -> None:
    owner, _, base = await _brand(client)
    await upload_document(client, base, owner, "गोवा के लिए सस्ती उड़ानें बुक करें".encode())
    hits = await _search(client, base, owner, "उड़ानें", mode="keyword")
    assert len(hits) == 1


async def test_search_never_crosses_organizations_or_brands(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner_a, org_a, base_a = await _brand(client)
    await upload_document(client, base_a, owner_a, b"Secret Andaman scuba package for partners")
    owner_b, _, base_b = await _brand(client)
    await upload_document(client, base_b, owner_b, b"Rajasthan desert safari itinerary")
    assert await _search(client, base_b, owner_b, "Andaman scuba package") == []
    # Org B's user cannot use org A's path at all.
    r = await client.get(
        f"{base_a}/knowledge/search", params={"q": "Andaman"}, headers=auth(owner_b)
    )
    assert r.status_code == 404
    # Brand scope inside one organization.
    second = await client.post(
        f"/api/v1/orgs/{org_a}/brands", json={"name": "Second"}, headers=auth(owner_a)
    )
    second_base = f"/api/v1/orgs/{org_a}/brands/{second.json()['id']}"
    assert await _search(client, second_base, owner_a, "Andaman scuba package") == []
    scoped, _ = await add_member(
        test_db,
        UUID(org_a),
        await user_id_of(client, owner_a),
        "viewer",
        [UUID(second.json()["id"])],
    )
    r = await client.get(
        f"{base_a}/knowledge/search", params={"q": "Andaman"}, headers=auth(scoped)
    )
    assert r.status_code == 404
    # Row-level security on knowledge_chunk itself is covered by the isolation suite.


async def test_no_text_and_embedding_outage(
    client: AsyncClient, embedder: SwitchableEmbedder
) -> None:
    owner, _, base = await _brand(client)
    empty = await upload_document(
        client, base, owner, b"<html><body><script>only()</script></body></html>", "text/html"
    )
    assert (empty["status"], empty["status_reason"]) == ("unparseable", "no_text_found")
    broken = await upload_document(client, base, owner, b"%PDF-1.4 broken", PDF)
    assert (broken["status"], broken["status_reason"]) == ("unparseable", "corrupt_pdf")
    # Unparseable originals passed every security check, so they stay downloadable.
    dl = await client.get(
        f"{base}/knowledge/documents/{broken['id']}/download", headers=auth(owner)
    )
    assert dl.status_code == 200

    embedder.down = True
    doc = await upload_document(client, base, owner, b"Monsoon offers for Munnar")
    assert (doc["status"], doc["status_reason"]) == ("failed", "embedding_unavailable")
    assert await _search(client, base, owner, "Munnar", mode="keyword") == []
    embedder.down = False
    retry = await client.post(
        f"{base}/knowledge/documents/{doc['id']}/complete", headers=auth(owner)
    )
    assert retry.status_code == 202
    assert len(await _search(client, base, owner, "Munnar", mode="keyword")) == 1


async def test_search_validation(client: AsyncClient) -> None:
    owner, _, base = await _brand(client)
    cases: list[dict[str, str | int]] = [
        {"q": "x"},
        {"q": "ok", "mode": "magic"},
        {"q": "ok", "limit": 500},
    ]
    for params in cases:
        r = await client.get(f"{base}/knowledge/search", params=params, headers=auth(owner))
        assert r.status_code == 422
