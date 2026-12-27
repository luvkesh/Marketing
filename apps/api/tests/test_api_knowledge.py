import base64
import json
from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import (
    EICAR,
    ScriptedScanner,
    add_member,
    auth,
    first_brand,
    make_client,
    new_org,
    new_sub,
    upload_document,
    user_id_of,
)

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def brand(client: AsyncClient) -> tuple[str, str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand_id = await first_brand(client, owner, org["id"])
    return owner, org["id"], f"/api/v1/orgs/{org['id']}/brands/{brand_id}"


# --- facts -------------------------------------------------------------------------------


async def test_fact_confirm_flow(
    client: AsyncClient, test_db: DbHandles, brand: tuple[str, str, str]
) -> None:
    owner, org_id, base = brand
    h = auth(owner)
    r = await client.put(
        f"{base}/facts/founded_year", json={"value": 2006, "source_ref": "mca.gov.in"}, headers=h
    )
    assert r.status_code == 200, r.text
    first = r.json()
    assert (first["status"], first["version"], first["is_current"]) == ("confirmed", 1, True)
    assert first["confirmed_by"] == str(await user_id_of(client, owner))
    assert first["confirmed_at"] is not None
    same = await client.put(
        f"{base}/facts/founded_year", json={"value": 2006, "source_ref": "mca.gov.in"}, headers=h
    )
    assert same.json()["id"] == first["id"]

    marketer, _ = await add_member(
        test_db, UUID(org_id), await user_id_of(client, owner), "marketer"
    )
    proposal = await client.post(
        f"{base}/facts/founded_year/proposals",
        json={"value": 2007, "rationale": "About page says 2007", "source_ref": "doc:1#p2"},
        headers=auth(marketer),
    )
    assert proposal.status_code == 201
    # A marketer can propose but cannot confirm.
    assert (
        await client.put(f"{base}/facts/founded_year", json={"value": 1}, headers=auth(marketer))
    ).status_code == 403
    overview = (await client.get(f"{base}/facts", headers=h)).json()
    assert [f["value"] for f in overview["confirmed"]] == [2006]
    assert [f["value"] for f in overview["proposals"]] == [2007]

    pid = proposal.json()["id"]
    accepted = await client.post(
        f"{base}/facts/proposals/{pid}/decision", json={"accept": True}, headers=h
    )
    assert accepted.json()["status"] == "confirmed"
    again = await client.post(
        f"{base}/facts/proposals/{pid}/decision", json={"accept": False}, headers=h
    )
    assert again.json()["code"] == "already_decided"

    history = (await client.get(f"{base}/facts/founded_year/history", headers=h)).json()
    assert [(f["version"], f["is_current"]) for f in history] == [(2, True), (1, False)]
    retracted = await client.delete(f"{base}/facts/founded_year", headers=h)
    assert retracted.json()["status"] == "retracted"
    assert (await client.get(f"{base}/facts", headers=h)).json()["confirmed"] == []


@pytest.mark.parametrize(
    ("key", "body"),
    [("Bad Key", {"value": 1}), ("ok_key", {"value": None}), ("x", {"value": 1})],
)
async def test_fact_validation(
    client: AsyncClient, brand: tuple[str, str, str], key: str, body: dict[str, object]
) -> None:
    owner, _, base = brand
    r = await client.put(f"{base}/facts/{key}", json=body, headers=auth(owner))
    assert r.status_code == 422


# --- documents ---------------------------------------------------------------------------


async def test_clean_upload_is_ingested_and_downloadable(
    client: AsyncClient, s3_store: S3ObjectStore, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    doc = await upload_document(client, base, owner, "Aertrip भारत travel FAQ".encode())
    assert (doc["status"], doc["scan_status"], doc["detected_type"]) == (
        "ready",
        "clean",
        "text/plain",
    )
    assert isinstance(doc["sha256"], str)
    assert len(doc["sha256"]) == 64
    url = (
        await client.get(f"{base}/knowledge/documents/{doc['id']}/download", headers=auth(owner))
    ).json()["url"]
    async with httpx.AsyncClient() as s3:
        got = await s3.get(url)
    assert got.content == "Aertrip भारत travel FAQ".encode()
    assert got.headers["content-disposition"].startswith("attachment")


async def test_html_is_never_served_as_html(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    page = b"<html><body><script>alert(1)</script>About us</body></html>"
    doc = await upload_document(client, base, owner, page, "text/html")
    assert doc["detected_type"] == "text/html"
    url = (
        await client.get(f"{base}/knowledge/documents/{doc['id']}/download", headers=auth(owner))
    ).json()["url"]
    async with httpx.AsyncClient() as s3:
        got = await s3.get(url)
    assert got.headers["content-type"].startswith("text/plain")


async def test_malware_is_quarantined_and_deleted(
    client: AsyncClient, s3_store: S3ObjectStore, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    doc = await upload_document(client, base, owner, b"harmless start " + EICAR)
    assert (doc["status"], doc["scan_status"], doc["scan_signature"]) == (
        "quarantined",
        "infected",
        "Eicar-Test-Signature",
    )
    key = f"org/{base.split('/')[4]}/brand/{base.split('/')[6]}/knowledge/{doc['id']}/original"
    assert await s3_store.head(key) is None
    dl = await client.get(f"{base}/knowledge/documents/{doc['id']}/download", headers=auth(owner))
    assert dl.json()["code"] == "not_downloadable"


@pytest.mark.parametrize(
    ("data", "content_type", "reason"),
    [
        (b"MZ\x90\x00\x03 windows executable", "application/pdf", "unsupported_type"),
        (b"plain words, declared as a PDF", "application/pdf", "type_mismatch"),
    ],
)
async def test_disguised_files_are_rejected(
    client: AsyncClient,
    brand: tuple[str, str, str],
    data: bytes,
    content_type: str,
    reason: str,
) -> None:
    owner, _, base = brand
    doc = await upload_document(client, base, owner, data, content_type)
    assert (doc["status"], doc["status_reason"]) == ("rejected", reason)


async def test_size_must_match_declaration(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    # The storage policy also enforces this on real S3/MinIO; the API re-checks regardless.
    doc = await upload_document(client, base, owner, b"0123456789", declared_size=4)
    assert (doc["status"], doc["status_reason"]) == ("rejected", "size_mismatch")


async def test_duplicates_are_rejected(client: AsyncClient, brand: tuple[str, str, str]) -> None:
    owner, _, base = brand
    first = await upload_document(client, base, owner, b"same bytes")
    second = await upload_document(client, base, owner, b"same bytes")
    assert second["status"] == "rejected"
    assert second["status_reason"] == f"duplicate_of:{first['id']}"


async def test_scanner_outage_fails_closed_and_can_retry(
    client: AsyncClient, scanner: ScriptedScanner, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    scanner.down = True
    doc = await upload_document(client, base, owner, b"waiting for the scanner")
    assert (doc["status"], doc["status_reason"], doc["scan_status"]) == (
        "failed",
        "scan_unavailable",
        "pending",
    )
    scanner.down = False
    retry = await client.post(
        f"{base}/knowledge/documents/{doc['id']}/complete", headers=auth(owner)
    )
    assert retry.status_code == 202
    after = (
        await client.get(f"{base}/knowledge/documents/{doc['id']}", headers=auth(owner))
    ).json()
    assert (after["status"], after["scan_status"]) == ("ready", "clean")


async def test_an_upload_is_from_outside_unless_said_to_be_our_own(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    unsaid = await upload_document(client, base, owner, b"A competitor brochure", source=None)
    assert unsaid["trust"] == "external_untrusted"
    outside = await upload_document(client, base, owner, b"A customer's letter", source="outside")
    assert outside["trust"] == "external_untrusted"
    own = await upload_document(client, base, owner, b"Our refund policy", source="own")
    assert own["trust"] == "internal"
    bad = await client.post(
        f"{base}/knowledge/documents",
        json={
            "title": "x",
            "filename": "x.txt",
            "content_type": "text/plain",
            "size_bytes": 3,
            "source": "internal",
        },
        headers=auth(owner),
    )
    assert bad.status_code == 422


async def test_upload_limits_and_states(client: AsyncClient, brand: tuple[str, str, str]) -> None:
    owner, _, base = brand
    url = f"{base}/knowledge/documents"
    body = {"title": "x", "filename": "x.svg", "size_bytes": 10}
    svg = await client.post(
        url, json={**body, "content_type": "image/svg+xml"}, headers=auth(owner)
    )
    assert (svg.status_code, svg.json()["code"]) == (415, "unsupported_type")
    big = await client.post(
        url,
        json={**body, "content_type": "application/pdf", "size_bytes": 10**9},
        headers=auth(owner),
    )
    assert (big.status_code, big.json()["code"]) == (413, "file_too_large")
    started = await client.post(
        url, json={**body, "content_type": "text/plain"}, headers=auth(owner)
    )
    doc_id = started.json()["document"]["id"]
    early = await client.post(f"{url}/{doc_id}/complete", headers=auth(owner))
    assert early.json()["code"] == "upload_missing"


async def test_an_upload_that_never_reached_storage_leaves_no_row(
    client: AsyncClient, test_db: DbHandles, brand: tuple[str, str, str]
) -> None:
    """t5-3: a failed upload left "Waiting for the file" in the list for good."""
    owner, _, base = brand
    url = f"{base}/knowledge/documents"
    body = {"title": "x", "filename": "x.txt", "size_bytes": 10, "content_type": "text/plain"}
    sent_nowhere = (await client.post(url, json=body, headers=auth(owner))).json()["document"]
    left = (await client.post(url, json=body, headers=auth(owner))).json()["document"]
    waiting = (await client.post(url, json=body, headers=auth(owner))).json()["document"]

    other_owner = new_sub()
    other_org = await new_org(client, other_owner)
    other_brand = await first_brand(client, other_owner, other_org["id"])
    other = f"/api/v1/orgs/{other_org['id']}/brands/{other_brand}/knowledge/documents"
    hidden = await client.post(f"{other}/{sent_nowhere['id']}/cancel", headers=auth(other_owner))
    assert hidden.status_code == 404

    cancel = f"{url}/{sent_nowhere['id']}/cancel"
    done = await client.post(cancel, headers=auth(owner))
    assert (done.status_code, done.json()["status_reason"]) == (200, "upload_cancelled")
    assert (await client.post(cancel, headers=auth(owner))).status_code == 200
    # A tab closed mid-upload: its row goes once the upload address has long expired.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE knowledge_document SET created_at = now() - interval '1 day' WHERE id = :id"
            ),
            {"id": left["id"]},
        )
    listed = [d["id"] for d in (await client.get(url, headers=auth(owner))).json()]
    assert sent_nowhere["id"] not in listed
    assert left["id"] not in listed
    assert waiting["id"] in listed

    doc = await upload_document(client, base, owner, b"plain words")
    kept = await client.post(f"{url}/{doc['id']}/cancel", headers=auth(owner))
    assert kept.status_code == 409


async def test_a_reused_upload_ticket_cannot_replace_a_checked_document(
    client: AsyncClient, s3_store: S3ObjectStore, brand: tuple[str, str, str]
) -> None:
    """The ticket stays valid for its TTL and can be POSTed again. It writes to a staging key
    only; ``verify`` copies the bytes it checked to the document's own key, so what is
    downloaded and ingested is what was scanned, whatever reaches the ticket later."""
    owner, _, base = brand
    clean = b"Opening hours: 9 to 5."
    r = await client.post(
        f"{base}/knowledge/documents",
        json={
            "title": "Doc",
            "filename": "doc.txt",
            "content_type": "text/plain",
            "size_bytes": len(clean),
        },
        headers=auth(owner),
    )
    assert r.status_code == 201, r.text
    ticket, doc_id = r.json()["upload"], r.json()["document"]["id"]
    key = f"org/{base.split('/')[4]}/brand/{base.split('/')[6]}/knowledge/{doc_id}/original"
    policy = json.loads(base64.b64decode(ticket["fields"]["policy"]))
    assert {"key": f"{key}.incoming"} in policy["conditions"]
    async with httpx.AsyncClient() as s3:
        sent = await s3.post(
            ticket["url"], data=ticket["fields"], files={"file": ("doc", clean, "text/plain")}
        )
        assert sent.status_code in {200, 201, 204}, sent.text
        done = await client.post(
            f"{base}/knowledge/documents/{doc_id}/complete", headers=auth(owner)
        )
        assert done.status_code == 202, done.text
        doc = (await client.get(f"{base}/knowledge/documents/{doc_id}", headers=auth(owner))).json()
        assert (doc["status"], doc["scan_status"]) == ("ready", "clean")
        # Checked and copied: the staging object is gone.
        assert await s3_store.head(f"{key}.incoming") is None

        evil = b"harmless" + EICAR
        again = await s3.post(
            ticket["url"], data=ticket["fields"], files={"file": ("doc", evil, "text/plain")}
        )
        assert again.status_code in {200, 201, 204}, again.text
        # Completing again does not re-open a checked document.
        refused = await client.post(
            f"{base}/knowledge/documents/{doc_id}/complete", headers=auth(owner)
        )
        assert refused.status_code == 409
        link = await client.get(
            f"{base}/knowledge/documents/{doc_id}/download", headers=auth(owner)
        )
        assert link.status_code == 200, link.text
        served = (await s3.get(link.json()["url"])).content
    assert served == clean
    assert await s3_store.read(key, 1000) == clean


async def test_presigned_policy_pins_type_and_size(s3_store: S3ObjectStore) -> None:
    ticket = await s3_store.presign_upload("k/1", "application/pdf", 1234, 60)
    policy = json.loads(base64.b64decode(ticket.fields["policy"]))
    assert {"Content-Type": "application/pdf"} in policy["conditions"]
    assert ["content-length-range", 1, 1234] in policy["conditions"]
    assert {"key": "k/1"} in policy["conditions"]


async def test_viewer_cannot_upload_or_confirm(
    client: AsyncClient, test_db: DbHandles, brand: tuple[str, str, str]
) -> None:
    owner, org_id, base = brand
    viewer, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "viewer")
    h = auth(viewer)
    assert (await client.get(f"{base}/knowledge/documents", headers=h)).status_code == 200
    assert (await client.get(f"{base}/facts", headers=h)).status_code == 200
    body = {"title": "x", "filename": "x", "content_type": "text/plain", "size_bytes": 1}
    assert (
        await client.post(f"{base}/knowledge/documents", json=body, headers=h)
    ).status_code == 403
    assert (await client.put(f"{base}/facts/k1", json={"value": 1}, headers=h)).status_code == 403
