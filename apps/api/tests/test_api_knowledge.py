import base64
import json
import socket
from collections.abc import AsyncIterator, Iterator
from uuid import UUID

import boto3
import httpx
import pytest
from botocore.config import Config
from httpx import AsyncClient
from moto.server import ThreadedMotoServer

from mos.core.malware import ScanError, ScanResult
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_malware import EICAR

pytestmark = pytest.mark.integration


class ScriptedScanner:
    """Test double: flags the EICAR test string, or fails on demand."""

    def __init__(self) -> None:
        self.down = False

    async def scan(self, data: bytes) -> ScanResult:
        if self.down:
            raise ScanError("clamd unavailable: test")
        if EICAR in data:
            return ScanResult("infected", "clamd", "Eicar-Test-Signature")
        return ScanResult("clean", "clamd")


@pytest.fixture(scope="session")
def store() -> Iterator[S3ObjectStore]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    client = boto3.client(
        "s3",
        region_name="ap-south-1",
        endpoint_url=f"http://127.0.0.1:{port}",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - local fake S3
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    s3 = S3ObjectStore(client, "mos-test")
    s3.ensure_bucket()
    yield s3
    server.stop()


@pytest.fixture
def scanner() -> ScriptedScanner:
    return ScriptedScanner()


@pytest.fixture
async def client(
    test_db: DbHandles, store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=store, scanner=scanner):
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


async def _upload(
    client: AsyncClient,
    base: str,
    owner: str,
    data: bytes,
    content_type: str = "text/plain",
    *,
    declared_size: int | None = None,
) -> dict[str, object]:
    r = await client.post(
        f"{base}/knowledge/documents",
        json={
            "title": "Doc",
            "filename": "doc.txt",
            "content_type": content_type,
            "size_bytes": declared_size or len(data),
        },
        headers=auth(owner),
    )
    assert r.status_code == 201, r.text
    ticket = r.json()["upload"]
    async with httpx.AsyncClient() as s3:
        put = await s3.post(
            ticket["url"], data=ticket["fields"], files={"file": ("doc", data, content_type)}
        )
    assert put.status_code in {200, 201, 204}, put.text
    doc_id = r.json()["document"]["id"]
    done = await client.post(f"{base}/knowledge/documents/{doc_id}/complete", headers=auth(owner))
    assert done.status_code == 202, done.text
    doc: dict[str, object] = (
        await client.get(f"{base}/knowledge/documents/{doc_id}", headers=auth(owner))
    ).json()
    return doc


async def test_clean_upload_is_stored_and_downloadable(
    client: AsyncClient, store: S3ObjectStore, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    doc = await _upload(client, base, owner, "Aertrip भारत travel FAQ".encode())
    assert (doc["status"], doc["scan_status"], doc["detected_type"]) == (
        "stored",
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
    doc = await _upload(client, base, owner, page, "text/html")
    assert doc["detected_type"] == "text/html"
    url = (
        await client.get(f"{base}/knowledge/documents/{doc['id']}/download", headers=auth(owner))
    ).json()["url"]
    async with httpx.AsyncClient() as s3:
        got = await s3.get(url)
    assert got.headers["content-type"].startswith("text/plain")


async def test_malware_is_quarantined_and_deleted(
    client: AsyncClient, store: S3ObjectStore, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    doc = await _upload(client, base, owner, b"harmless start " + EICAR)
    assert (doc["status"], doc["scan_status"], doc["scan_signature"]) == (
        "quarantined",
        "infected",
        "Eicar-Test-Signature",
    )
    key = f"org/{base.split('/')[4]}/brand/{base.split('/')[6]}/knowledge/{doc['id']}/original"
    assert await store.head(key) is None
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
    doc = await _upload(client, base, owner, data, content_type)
    assert (doc["status"], doc["status_reason"]) == ("rejected", reason)


async def test_size_must_match_declaration(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    # The storage policy also enforces this on real S3/MinIO; the API re-checks regardless.
    doc = await _upload(client, base, owner, b"0123456789", declared_size=4)
    assert (doc["status"], doc["status_reason"]) == ("rejected", "size_mismatch")


async def test_duplicates_are_rejected(client: AsyncClient, brand: tuple[str, str, str]) -> None:
    owner, _, base = brand
    first = await _upload(client, base, owner, b"same bytes")
    second = await _upload(client, base, owner, b"same bytes")
    assert second["status"] == "rejected"
    assert second["status_reason"] == f"duplicate_of:{first['id']}"


async def test_scanner_outage_fails_closed_and_can_retry(
    client: AsyncClient, scanner: ScriptedScanner, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    scanner.down = True
    doc = await _upload(client, base, owner, b"waiting for the scanner")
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
    assert (after["status"], after["scan_status"]) == ("stored", "clean")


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


async def test_presigned_policy_pins_type_and_size(store: S3ObjectStore) -> None:
    ticket = await store.presign_upload("k/1", "application/pdf", 1234, 60)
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
