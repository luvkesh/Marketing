"""The asset library (backlog 4.3.1): images are uploaded through a presigned POST, checked
after the upload (type from the bytes, malware, size, SHA-256, image size and perceptual
hash, decoded in a child process) and kept once per brand."""

import io
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative import inspect as images
from mos.creative.models import AssetVersion
from mos.model_gateway.providers.fake_media import tiny_mp4
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import (
    EICAR,
    add_member,
    auth,
    first_brand,
    make_client,
    new_org,
    new_sub,
    user_id_of,
)

pytestmark = pytest.mark.integration
SVG = b"<svg xmlns='http://www.w3.org/2000/svg'><script>x()</script></svg>"


def picture(fmt: str = "PNG", *, size: tuple[int, int] = (64, 48), shade: int = 0) -> bytes:
    """A small picture: a gradient with a dark square; ``shade`` nudges its colours."""
    image = Image.new("RGB", size)
    width, height = size
    for x in range(width):
        for y in range(height):
            image.putpixel((x, y), ((x * 4 + shade) % 256, (y * 5) % 256, 120))
    ImageDraw.Draw(image).rectangle((8, 8, 24, 24), fill=(10, 10, 10))
    out = io.BytesIO()
    image.save(out, fmt)
    return out.getvalue()


def other_picture() -> bytes:
    image = Image.new("RGB", (64, 48), (240, 240, 240))
    ImageDraw.Draw(image).ellipse((20, 4, 60, 44), fill=(200, 30, 30))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def brand(client: AsyncClient) -> dict[str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand_id = await first_brand(client, owner, org["id"])
    return {
        "owner": owner,
        "org": org["id"],
        "brand": brand_id,
        "base": f"/api/v1/orgs/{org['id']}/brands/{brand_id}",
    }


async def _send(ticket: dict[str, Any], data: bytes, content_type: str) -> None:
    async with httpx.AsyncClient() as s3:
        put = await s3.post(
            ticket["url"], data=ticket["fields"], files={"file": ("f", data, content_type)}
        )
    assert put.status_code in {200, 201, 204}, put.text


async def _complete(client: AsyncClient, b: dict[str, str], version_id: str) -> dict[str, Any]:
    done = await client.post(
        f"{b['base']}/asset-versions/{version_id}/complete", headers=auth(b["owner"])
    )
    assert done.status_code == 202, done.text
    got = await client.get(f"{b['base']}/asset-versions/{version_id}", headers=auth(b["owner"]))
    assert got.status_code == 200, got.text
    version: dict[str, Any] = got.json()
    return version


async def upload(
    client: AsyncClient,
    b: dict[str, str],
    data: bytes,
    content_type: str = "image/png",
    *,
    title: str = "Hill station banner",
    tags: list[str] | None = None,
    kind: str = "image",
    size: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Uploads a new asset; returns it and its first version after the checks."""
    r = await client.post(
        f"{b['base']}/assets",
        json={
            "title": title,
            "kind": kind,
            "tags": tags or [],
            "filename": "picture.png",
            "content_type": content_type,
            "size_bytes": size or len(data),
        },
        headers=auth(b["owner"]),
    )
    assert r.status_code == 201, r.text
    started = r.json()
    await _send(started["upload"], data, content_type)
    return started["asset"], await _complete(client, b, started["version"]["id"])


def key(b: dict[str, str], asset_id: str, version_id: str) -> str:
    return f"org/{b['org']}/brand/{b['brand']}/assets/{asset_id}/{version_id}/original"


# --- pure parts ----------------------------------------------------------------------------


def test_the_type_comes_from_the_bytes() -> None:
    assert images.detect(picture("PNG")) == images.PNG
    assert images.detect(picture("JPEG")) == images.JPEG
    assert images.detect(picture("WEBP")) == images.WEBP
    with pytest.raises(images.InspectError, match="unsupported_type"):
        images.detect(SVG)
    with pytest.raises(images.InspectError, match="type_mismatch"):
        images.resolve(images.PNG, picture("JPEG"))
    with pytest.raises(images.InspectError, match="empty_file"):
        images.detect(b"")


async def test_the_child_measures_and_hashes_an_image() -> None:
    facts = await images.inspect(picture(), images.PNG)
    assert (facts.width, facts.height, len(facts.phash)) == (64, 48, 16)
    again = await images.inspect(picture("JPEG"), images.JPEG)
    # The same picture in another format hashes almost the same; another picture does not.
    assert images.distance(facts.phash, again.phash) <= images.SIMILAR_BITS
    unlike = await images.inspect(other_picture(), images.PNG)
    assert images.distance(facts.phash, unlike.phash) > images.SIMILAR_BITS
    whole = picture()
    truncated = whole[: len(whole) // 2]
    with pytest.raises(images.InspectError, match="unreadable_image"):
        await images.inspect(truncated, images.PNG)


async def test_a_decompression_bomb_is_refused() -> None:
    out = io.BytesIO()
    Image.new("1", (12_000, 12_000)).save(out, "PNG")  # small file, 144 megapixels
    with pytest.raises(images.InspectError, match="image_too_large"):
        await images.inspect(out.getvalue(), images.PNG)


# --- uploads -------------------------------------------------------------------------------


async def test_an_image_is_checked_measured_and_kept(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, brand: dict[str, str]
) -> None:
    b = brand
    asset, version = await upload(client, b, picture(), tags=["Monsoon ", "hills", "monsoon"])
    assert (asset["kind"], asset["title"], asset["tags"]) == (
        "image",
        "Hill station banner",
        ["monsoon", "hills"],
    )
    assert (version["status"], version["origin"], version["version"]) == (
        "stored",
        "uploaded",
        1,
    )
    assert (version["detected_type"], version["width"], version["height"]) == (
        "image/png",
        64,
        48,
    )
    assert len(version["sha256"]) == 64
    assert len(version["phash"]) == 16
    assert (version["scan_status"], version["similar_to"], version["duplicate_of_id"]) == (
        "clean",
        [],
        None,
    )
    assert version["created_by_id"] == str(await user_id_of(client, b["owner"]))

    shown = (await client.get(f"{b['base']}/assets/{asset['id']}", headers=auth(b["owner"]))).json()
    assert shown["current_version"]["id"] == version["id"]
    assert [v["id"] for v in shown["versions"]] == [version["id"]]
    download = await client.get(
        f"{b['base']}/asset-versions/{version['id']}/download", headers=auth(b["owner"])
    )
    assert download.status_code == 200, download.text
    assert download.headers["cache-control"] == "no-store"
    async with httpx.AsyncClient() as s3:
        fetched = await s3.get(download.json()["url"])
    assert fetched.content == picture()

    # A new version of the same asset: numbered, and listed newest first.
    started = await client.post(
        f"{b['base']}/assets/{asset['id']}/versions",
        json={"filename": "v2.jpg", "content_type": "image/jpeg", "size_bytes": 10},
        headers=auth(b["owner"]),
    )
    assert started.status_code == 201, started.text
    second = started.json()["version"]
    assert (second["version"], second["status"]) == (2, "awaiting_upload")
    data = other_picture()
    started = await client.post(
        f"{b['base']}/assets/{asset['id']}/versions",
        json={"filename": "v3.png", "content_type": "image/png", "size_bytes": len(data)},
        headers=auth(b["owner"]),
    )
    await _send(started.json()["upload"], data, "image/png")
    third = await _complete(client, b, started.json()["version"]["id"])
    assert (third["version"], third["status"]) == (3, "stored")
    shown = (await client.get(f"{b['base']}/assets/{asset['id']}", headers=auth(b["owner"]))).json()
    assert [v["version"] for v in shown["versions"]] == [3, 2, 1]
    assert shown["current_version"]["version"] == 3

    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = (
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(version["id"]))
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert actions == [
        "asset_version.upload_started",
        "asset_version.upload_completed",
        "asset_version.stored",
    ]


async def test_the_same_bytes_are_kept_once_and_lookalikes_are_named(
    client: AsyncClient, s3_store: S3ObjectStore, brand: dict[str, str]
) -> None:
    b = brand
    _, first = await upload(client, b, picture())
    asset, again = await upload(client, b, picture(), title="Same banner again")
    assert (again["status"], again["duplicate_of_id"]) == ("duplicate", first["id"])
    assert await s3_store.head(key(b, asset["id"], again["id"])) is None
    shown = (await client.get(f"{b['base']}/assets/{asset['id']}", headers=auth(b["owner"]))).json()
    assert shown["current_version"] is None
    # A new asset whose only file was a copy is empty: it leaves the library's default view.
    assert shown["status"] == "archived"
    listed = (await client.get(f"{b['base']}/assets", headers=auth(b["owner"]))).json()
    assert asset["id"] not in {a["id"] for a in listed}
    # Nor is it listed with the archived files, and it cannot come back empty (t5 B1).
    archived = await client.get(
        f"{b['base']}/assets", params={"status": "archived"}, headers=auth(b["owner"])
    )
    assert asset["id"] not in {a["id"] for a in archived.json()}
    restore = await client.post(
        f"{b['base']}/assets/{asset['id']}/status",
        json={"status": "active"},
        headers=auth(b["owner"]),
    )
    assert (restore.status_code, restore.json()["code"]) == (409, "asset_empty")

    # A slightly different rendering of the picture is kept, naming the lookalike.
    _, near = await upload(client, b, picture(shade=3), title="Banner, warmer")
    assert near["status"] == "stored"
    assert near["similar_to"] == [first["id"]]
    _, unlike = await upload(client, b, other_picture(), title="Red sun")
    assert unlike["similar_to"] == []

    # Another brand may keep the same bytes.
    other = await client.post(
        f"/api/v1/orgs/{b['org']}/brands",
        json={"name": "Second brand"},
        headers=auth(b["owner"]),
    )
    assert other.status_code == 201, other.text
    second = {**b, "brand": other.json()["id"]}
    second["base"] = f"/api/v1/orgs/{b['org']}/brands/{second['brand']}"
    _, theirs = await upload(client, second, picture())
    assert theirs["status"] == "stored"


@pytest.mark.parametrize(
    ("data", "content_type", "reason"),
    [
        (SVG, "image/png", "unsupported_type"),
        (picture("JPEG"), "image/png", "type_mismatch"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png", "unreadable_image"),
    ],
)  # fmt: skip
async def test_disguised_and_broken_images_are_rejected(
    client: AsyncClient,
    s3_store: S3ObjectStore,
    brand: dict[str, str],
    data: bytes,
    content_type: str,
    reason: str,
) -> None:
    asset, version = await upload(client, brand, data, content_type)
    assert (version["status"], version["status_reason"]) == ("rejected", reason)
    assert version["sha256"] is None
    shown = await client.get(f"{brand['base']}/assets/{asset['id']}", headers=auth(brand["owner"]))
    assert shown.json()["status"] == "archived"
    archived = await client.get(
        f"{brand['base']}/assets", params={"status": "archived"}, headers=auth(brand["owner"])
    )
    assert asset["id"] not in {a["id"] for a in archived.json()}
    assert await s3_store.head(key(brand, asset["id"], version["id"])) is None
    refused = await client.get(
        f"{brand['base']}/asset-versions/{version['id']}/download", headers=auth(brand["owner"])
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "not_downloadable")


async def test_malware_is_quarantined_and_a_scanner_outage_fails_closed(
    client: AsyncClient,
    s3_store: S3ObjectStore,
    scanner: ScriptedScanner,
    brand: dict[str, str],
) -> None:
    b = brand
    infected = picture() + EICAR
    asset, version = await upload(client, b, infected)
    assert (version["status"], version["status_reason"], version["scan_status"]) == (
        "quarantined",
        "malware_detected",
        "infected",
    )
    assert await s3_store.head(key(b, asset["id"], version["id"])) is None

    scanner.down = True
    _, waiting = await upload(client, b, other_picture())
    assert (waiting["status"], waiting["status_reason"]) == ("failed", "scan_unavailable")
    scanner.down = False
    retried = await _complete(client, b, waiting["id"])
    assert retried["status"] == "stored"


async def test_limits_kinds_and_sizes(client: AsyncClient, brand: dict[str, str]) -> None:
    b = brand
    base = {"title": "x", "filename": "x.png", "size_bytes": 10}
    for body, status, code in (
        ({**base, "content_type": "image/svg+xml"}, 422, "validation_failed"),
        ({**base, "content_type": "image/png", "kind": "video"}, 415, "unsupported_type"),
        ({**base, "content_type": "video/mp4"}, 415, "unsupported_type"),
        ({**base, "content_type": "image/png", "kind": "template"}, 422, "validation_failed"),
        ({**base, "content_type": "image/png", "size_bytes": 10**12}, 413, "file_too_large"),
        ({**base, "content_type": "image/png", "tags": ["t"] * 21}, 422, "validation_failed"),
        ({**base, "content_type": "image/png", "title": "   "}, 422, "validation_failed"),
    ):
        r = await client.post(f"{b['base']}/assets", json=body, headers=auth(b["owner"]))
        assert (r.status_code, r.json()["code"]) == (status, code), r.text
    _, version = await upload(client, b, picture(), size=10)
    assert (version["status"], version["status_reason"]) == ("rejected", "size_mismatch")
    again = await client.post(
        f"{b['base']}/asset-versions/{version['id']}/complete", headers=auth(b["owner"])
    )
    assert (again.status_code, again.json()["code"]) == (409, "invalid_state")


async def test_a_video_is_uploaded_and_checked_like_a_picture(
    client: AsyncClient, brand: dict[str, str]
) -> None:
    """The Studio's creation box takes videos too: an MP4 is checked from its bytes and
    kept with its size and length; another file sent as a video is refused."""
    b = brand
    clip = tiny_mp4(720, 1280, 5, b"own clip")
    asset, version = await upload(client, b, clip, "video/mp4", kind="video", title="Our shop")
    assert asset["kind"] == "video"
    assert (version["status"], version["detected_type"]) == ("stored", "video/mp4")
    assert (version["width"], version["height"], version["duration_ms"]) == (720, 1280, 5000)
    _, fake = await upload(client, b, picture(), "video/mp4", kind="video", title="Not a clip")
    assert (fake["status"], fake["status_reason"]) == ("rejected", "type_mismatch")


async def test_search_archive_and_restore(client: AsyncClient, brand: dict[str, str]) -> None:
    b = brand
    hills, _ = await upload(client, b, picture(), title="Hill station banner", tags=["monsoon"])
    logo, _ = await upload(client, b, other_picture(), title="Brand logo", kind="logo")

    async def listed(**query: str) -> list[str]:
        r = await client.get(f"{b['base']}/assets", params=query, headers=auth(b["owner"]))
        assert r.status_code == 200, r.text
        return [a["title"] for a in r.json()]

    assert await listed() == ["Brand logo", "Hill station banner"]
    assert await listed(kind="logo") == ["Brand logo"]
    assert await listed(q="STATION") == ["Hill station banner"]
    assert await listed(q="monsoon") == ["Hill station banner"]
    # The library shows tags as "#monsoon" (t5 B4).
    assert await listed(q="#monsoon") == ["Hill station banner"]
    assert await listed(q="#") == ["Brand logo", "Hill station banner"]
    assert await listed(tag="Monsoon") == ["Hill station banner"]
    assert await listed(q="100%_") == []
    # Bug t5-9: the next page, and how many there are in all with the same filters.
    assert await listed(limit="1", offset="1") == ["Hill station banner"]

    async def counted(**query: str) -> int:
        r = await client.get(f"{b['base']}/assets/count", params=query, headers=auth(b["owner"]))
        assert r.status_code == 200, r.text
        return int(r.json()["total"])

    assert await counted() == 2
    assert await counted(kind="logo") == 1
    assert await counted(q="nothing like it") == 0

    archived = await client.post(
        f"{b['base']}/assets/{logo['id']}/status",
        json={"status": "archived"},
        headers=auth(b["owner"]),
    )
    assert archived.json()["status"] == "archived"
    assert await listed() == ["Hill station banner"]
    assert await listed(status="archived") == ["Brand logo"]
    blocked = await client.post(
        f"{b['base']}/assets/{logo['id']}/versions",
        json={"filename": "l.png", "content_type": "image/png", "size_bytes": 5},
        headers=auth(b["owner"]),
    )
    assert (blocked.status_code, blocked.json()["code"]) == (409, "asset_archived")
    await client.post(
        f"{b['base']}/assets/{logo['id']}/status",
        json={"status": "active"},
        headers=auth(b["owner"]),
    )
    assert await listed() == ["Brand logo", "Hill station banner"]
    assert hills["id"] != logo["id"]


async def test_viewers_read_marketers_upload_and_other_brands_see_nothing(
    client: AsyncClient, test_db: DbHandles, brand: dict[str, str]
) -> None:
    b = brand
    asset, version = await upload(client, b, picture())
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    marketer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "marketer")
    body = {"title": "x", "filename": "x.png", "content_type": "image/png", "size_bytes": 10}
    assert (
        await client.post(f"{b['base']}/assets", json=body, headers=auth(viewer))
    ).status_code == 403
    assert (
        await client.post(f"{b['base']}/assets", json=body, headers=auth(marketer))
    ).status_code == 201
    seen = await client.get(f"{b['base']}/assets/{asset['id']}", headers=auth(viewer))
    assert seen.status_code == 200
    assert (
        await client.post(
            f"{b['base']}/assets/{asset['id']}/status",
            json={"status": "archived"},
            headers=auth(viewer),
        )
    ).status_code == 403

    other_owner = new_sub()
    other_org = await new_org(client, other_owner)
    other_brand = await first_brand(client, other_owner, other_org["id"])
    other = f"/api/v1/orgs/{other_org['id']}/brands/{other_brand}"
    for path in (f"/assets/{asset['id']}", f"/asset-versions/{version['id']}"):
        hidden = await client.get(f"{other}{path}", headers=auth(other_owner))
        assert hidden.status_code == 404, path
    assert (await client.get(f"{other}/assets", headers=auth(other_owner))).json() == []
    counted = await client.get(f"{other}/assets/count", headers=auth(other_owner))
    assert counted.json() == {"total": 0}


async def test_the_database_keeps_versions_consistent(
    client: AsyncClient, test_db: DbHandles, brand: dict[str, str]
) -> None:
    b = brand
    asset, version = await upload(client, b, picture())
    ctx = OrgContext(UUID(b["org"]), "system", None)
    for change in (
        "status = 'stored', sha256 = NULL",  # kept bytes are hashed
        "status = 'duplicate'",  # a duplicate names the kept version
        "status = 'rejected', status_reason = NULL",  # a refusal says why
        "cost_nanos = -1",
        "origin = 'generated'",  # a generated version says how
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(
                    text(f"UPDATE asset_version SET {change} WHERE id = :id"),  # noqa: S608
                    {"id": version["id"]},
                )
    # The same bytes cannot be kept twice for a brand, even around the service.
    with pytest.raises(IntegrityError):
        async with tenant_session(ctx, test_db.app_maker) as session:
            row = await session.get(AssetVersion, UUID(version["id"]))
            assert row is not None
            session.add(
                AssetVersion(
                    organization_id=row.organization_id,
                    brand_id=row.brand_id,
                    asset_id=row.asset_id,
                    version=9,
                    origin="uploaded",
                    status="stored",
                    filename="x.png",
                    declared_type="image/png",
                    detected_type="image/png",
                    size_bytes=1,
                    storage_key="k",
                    sha256=row.sha256,
                    similar_to=[],
                    scan_status="clean",
                    created_by_type="system",
                )
            )
    for statement in (
        "DELETE FROM asset_version WHERE id = :id",
        "DELETE FROM creative_asset WHERE id = :asset",
    ):
        with pytest.raises(DBAPIError):  # archived or superseded, never deleted
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement), {"id": version["id"], "asset": asset["id"]})


async def _start(client: AsyncClient, b: dict[str, str], title: str) -> dict[str, Any]:
    r = await client.post(
        f"{b['base']}/assets",
        json={
            "title": title,
            "kind": "image",
            "filename": "p.png",
            "content_type": "image/png",
            "size_bytes": 100,
        },
        headers=auth(b["owner"]),
    )
    assert r.status_code == 201, r.text
    started: dict[str, Any] = r.json()
    return started


async def test_an_upload_that_never_reached_storage_leaves_no_empty_card(
    client: AsyncClient, test_db: DbHandles, brand: dict[str, str]
) -> None:
    """t5-1: a failed or cancelled upload left a "No checked version yet" card for good."""
    b = brand
    started = await _start(client, b, "Sent nowhere")
    version_id = started["version"]["id"]
    cancel = f"{b['base']}/asset-versions/{version_id}/cancel"

    # Another organization cannot end it.
    other_owner = new_sub()
    other_org = await new_org(client, other_owner)
    other_brand = await first_brand(client, other_owner, other_org["id"])
    other = f"/api/v1/orgs/{other_org['id']}/brands/{other_brand}/asset-versions/{version_id}"
    assert (await client.post(f"{other}/cancel", headers=auth(other_owner))).status_code == 404

    done = await client.post(cancel, headers=auth(b["owner"]))
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["status_reason"]) == ("rejected", "upload_cancelled")
    # Again is the same answer, not an error.
    assert (await client.post(cancel, headers=auth(b["owner"]))).status_code == 200
    listed = await client.get(f"{b['base']}/assets", headers=auth(b["owner"]))
    assert started["asset"]["id"] not in [a["id"] for a in listed.json()]
    asset = await client.get(
        f"{b['base']}/assets/{started['asset']['id']}", headers=auth(b["owner"])
    )
    assert asset.json()["status"] == "archived"

    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = set(
            await session.scalars(
                select(AuditEvent.action).where(AuditEvent.entity_id == UUID(version_id))
            )
        )
    assert "asset_version.upload_cancelled" in actions

    # A version that has its file is not cancelled.
    _, kept = await upload(client, b, picture())
    refused = await client.post(
        f"{b['base']}/asset-versions/{kept['id']}/cancel", headers=auth(b["owner"])
    )
    assert refused.status_code == 409


async def test_an_upload_left_unfinished_ends_at_the_next_upload(
    client: AsyncClient, test_db: DbHandles, brand: dict[str, str]
) -> None:
    """A tab closed mid-upload: once its address has long expired, the next upload ends it."""
    b = brand
    left = await _start(client, b, "Tab closed")
    fresh = await _start(client, b, "Still uploading")
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE asset_version SET created_at = now() - interval '1 day' WHERE id = :id"),
            {"id": left["version"]["id"]},
        )
    await _start(client, b, "Next one")
    listed = [
        a["id"] for a in (await client.get(f"{b['base']}/assets", headers=auth(b["owner"]))).json()
    ]
    assert left["asset"]["id"] not in listed
    # One still within its upload time is left alone.
    assert fresh["asset"]["id"] in listed


async def test_a_reused_upload_ticket_cannot_replace_a_checked_version(
    client: AsyncClient, s3_store: S3ObjectStore, brand: dict[str, str]
) -> None:
    """The ticket writes to a staging key only; ``verify`` copies the bytes it checked to the
    version's own key, so publishing, generation inputs and download links use what was
    scanned and inspected, whatever reaches the ticket later."""
    b = brand
    clean = picture()
    r = await client.post(
        f"{b['base']}/assets",
        json={
            "title": "Banner",
            "kind": "image",
            "tags": [],
            "filename": "picture.png",
            "content_type": "image/png",
            "size_bytes": len(clean),
        },
        headers=auth(b["owner"]),
    )
    assert r.status_code == 201, r.text
    started = r.json()
    final = key(b, started["asset"]["id"], started["version"]["id"])
    await _send(started["upload"], clean, "image/png")
    version = await _complete(client, b, started["version"]["id"])
    assert version["status"] == "stored"
    assert await s3_store.head(f"{final}.incoming") is None

    # The same, still valid ticket, with other bytes.
    await _send(started["upload"], picture(shade=90) + EICAR, "image/png")
    link = await client.get(
        f"{b['base']}/asset-versions/{version['id']}/download", headers=auth(b["owner"])
    )
    assert link.status_code == 200, link.text
    async with httpx.AsyncClient() as s3:
        served = (await s3.get(link.json()["url"])).content
    assert served == clean
    assert await s3_store.read(final, 10_000_000) == clean
