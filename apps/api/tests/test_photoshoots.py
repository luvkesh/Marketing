"""Studio pictures from the owner's own photo (backlog S.2): the product is cut out once
per photo and placed on plain or painted backgrounds; its own pixels are never the
model's; every picture is checked like an upload, keyed, costed and licensed."""

import io
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import text

from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative import assets, photo_stage, photoshoots
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_template_renders import stored

RED = (200, 30, 30)
OWNED = {"basis": "owned"}
CUT, PAINT = 70_000_000, 70_000_000


def photo(size: tuple[int, int] = (800, 600), colour: tuple[int, int, int] = RED) -> bytes:
    """A plain photo: the fake provider keeps the ellipse in its middle as the product."""
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def cut_out(size: tuple[int, int] = (800, 600)) -> bytes:
    picture = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(picture).ellipse((250, 100, 550, 500), fill=(*RED, 255))
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def pixels(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")


def near(found: Any, wanted: tuple[int, int, int]) -> bool:
    """The same colour, within what JPEG's rounding moves a flat area by."""
    return all(abs(a - b) <= 3 for a, b in zip(found, wanted, strict=True))


# --- the picture work, in its child process -------------------------------------------------


async def test_a_phone_photo_is_turned_sized_down_and_stripped() -> None:
    tall = Image.new("RGB", (4000, 3000), (90, 120, 60))
    exif = Image.Exif()
    exif[0x0112] = 6  # held upright: the stored rows are turned a quarter
    exif[0x010F] = "PhoneMaker"
    out = io.BytesIO()
    tall.save(out, "JPEG", exif=exif)
    prepared = await photo_stage.prepare(out.getvalue())
    assert (prepared.mime, prepared.width, prepared.height) == ("image/jpeg", 1536, 2048)
    with Image.open(io.BytesIO(prepared.content)) as read:
        assert (read.format, read.size) == ("JPEG", (1536, 2048))
        assert len(read.getexif()) == 0

    with pytest.raises(photo_stage.StageError, match="unreadable_image"):
        await photo_stage.prepare(b"not an image")
    with pytest.raises(photo_stage.StageError, match="photo_too_small"):
        await photo_stage.prepare(photo((63, 100)))
    with pytest.raises(photo_stage.StageError, match="photo_too_narrow"):
        await photo_stage.prepare(photo((1000, 300)))


def test_the_product_stands_centred_a_little_below_the_middle() -> None:
    left, top, width, height = photo_stage.place((300, 400), (1024, 1024))
    assert (width, height) == (553, 737)  # 72% of the canvas height
    assert left == (1024 - 553) // 2
    assert top + height == round(1024 * 0.86)
    # A small product is enlarged at most twice.
    assert photo_stage.place((50, 50), (1024, 1024))[2:] == (100, 100)


async def test_plain_and_painted_pictures_keep_the_products_own_pixels() -> None:
    cut = cut_out()
    plain = await photo_stage.plain(cut, 1024, 1024, "#ffffff", "#ececec")
    assert (plain.mime, plain.width, plain.height) == ("image/jpeg", 1024, 1024)
    drawn = pixels(plain.content)
    assert drawn.getpixel((512, 512)) == RED
    assert drawn.getpixel((5, 5)) == (255, 255, 255)
    assert drawn.getpixel((5, 1018)) == (236, 236, 236)

    base, mask = await photo_stage.scene(cut, 896, 1120)
    assert pixels(base.content).getpixel((448, 560)) == RED
    assert pixels(base.content).getpixel((5, 5)) == photo_stage.NEUTRAL
    with Image.open(io.BytesIO(mask)) as read:
        assert (read.mode, read.size) == ("L", (896, 1120))
        # White is painted: everything but the product.
        assert (read.getpixel((5, 5)), read.getpixel((448, 560))) == (255, 0)

    # Whatever the model painted, even over the product, the photo's product is on top.
    painted = io.BytesIO()
    Image.new("RGB", (1024, 1024), (10, 200, 10)).save(painted, "PNG")
    done = await photo_stage.finish(painted.getvalue(), cut, 896, 1120)
    final = pixels(done.content)
    assert final.size == (896, 1120)
    assert near(final.getpixel((448, 560)), RED)
    assert near(final.getpixel((5, 5)), (10, 200, 10))

    empty = io.BytesIO()
    Image.new("RGBA", (200, 200), (0, 0, 0, 0)).save(empty, "PNG")
    with pytest.raises(photo_stage.StageError, match="no_subject"):
        await photo_stage.plain(empty.getvalue(), 512, 512, "#ffffff", "#ffffff")
    with pytest.raises(photo_stage.StageError, match="bad_colour"):
        await photo_stage.plain(cut, 512, 512, "white", "#ffffff")


# --- the API ---------------------------------------------------------------------------------


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def shoot(t: Team, source: str, who: str = "marketer", **fields: Any) -> Any:
    body = {"source_version_id": source, "look": "white", **fields}
    return await t.call(who, "POST", "/assets/photo-shoots", body)


async def bytes_of(t: Team, store: S3ObjectStore, version: dict[str, Any]) -> bytes:
    key = assets.storage_key(
        UUID(t.org), UUID(t.brand), UUID(version["asset_id"]), UUID(version["id"])
    )
    return await store.read(key, 10_000_000)


async def ledger(t: Team, test_db: DbHandles) -> list[tuple[str, str, int]]:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        rows = await s.execute(
            text("SELECT task_type, model, cost_nanos FROM model_usage ORDER BY created_at, id")
        )
        return [(r[0], r[1], r[2]) for r in rows]


@pytest.mark.integration
async def test_the_looks_say_what_each_costs(t: Team) -> None:
    r = await t.call("viewer", "GET", "/photo-shoots/looks")
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["available"], out["currency"], out["cutout_cost_nanos"]) == (True, "USD", CUT)
    assert out["shapes"] == ["1:1", "4:5", "9:16"]
    by_key = {look["key"]: look for look in out["looks"]}
    assert set(by_key) == set(photoshoots.LOOKS)
    assert (by_key["white"]["kind"], by_key["white"]["cost_nanos"]) == ("plain", 0)
    assert (by_key["marble"]["kind"], by_key["marble"]["cost_nanos"]) == ("scene", PAINT)
    assert [k for k, look in by_key.items() if look["needs_colour"]] == ["colour"]
    # A short video from a picture: 5 seconds at the fake's 720p price.
    assert (out["video_cost_nanos"], out["video_seconds"]) == (500_000_000, 5)
    # A second at each size, for the price of the length and size a person picks (t5 B9).
    seconds = out["video_second_nanos"]
    assert set(seconds) == {"540p", "720p"}
    assert seconds["720p"] * 5 == out["video_cost_nanos"]


@pytest.mark.integration
async def test_a_photo_becomes_a_studio_picture_and_its_cut_out_is_kept(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    source = await stored(t, test_db, s3_store, photo(), licence=OWNED)
    r = await shoot(t, source, tags=["Diwali"])
    assert r.status_code == 201, r.text
    made = r.json()
    version = made["version"]
    assert (made["reused"], made["cost_nanos"], made["currency"]) == (False, CUT, "USD")
    assert (made["asset"]["kind"], made["asset"]["title"]) == ("image", "Image · Clean white")
    assert made["asset"]["tags"] == ["studio-picture", "white", "diwali"]
    assert (version["origin"], version["version"], version["cost_nanos"]) == ("generated", 1, 0)
    generation = version["generation"]
    assert (generation["kind"], generation["look"], generation["shape"]) == (
        "picture",
        "white",
        "1:1",
    )
    assert (generation["source_version_id"], generation["cutout_version_id"]) == (
        source,
        made["cutout_version_id"],
    )
    assert (generation["provider"], generation["prompt"]) == (None, None)
    # The cut-out is the photo's product on nothing, an asset of its own.
    cut = (await t.call("viewer", "GET", f"/asset-versions/{made['cutout_version_id']}")).json()
    assert (cut["status"], cut["detected_type"], cut["cost_nanos"]) == ("stored", "image/png", CUT)
    assert (cut["generation"]["kind"], cut["generation"]["model"]) == ("cutout", "fake-cutout-1")
    cut_asset = (await t.call("viewer", "GET", f"/assets/{cut['asset_id']}")).json()
    assert (cut_asset["title"], cut_asset["tags"]) == ("Image (cut-out)", ["cut-out"])
    # The upload checks ran after the response.
    checked = (await t.call("viewer", "GET", f"/asset-versions/{version['id']}")).json()
    assert (checked["status"], checked["scan_status"], checked["width"], checked["height"]) == (
        "stored",
        "clean",
        1024,
        1024,
    )
    drawn = pixels(await bytes_of(t, s3_store, version))
    assert (drawn.getpixel((512, 512)), drawn.getpixel((5, 5))) == (RED, (255, 255, 255))
    # Both are licensed as generated, naming the provider and the photo.
    licence = made["asset"]["licence"]
    assert (licence["basis"], licence["licensor"]) == ("generated", "fake (fake-cutout-1)")
    assert "Made from the brand's photo 'Image'" in licence["terms"]
    assert cut_asset["licence"]["basis"] == "generated"
    assert await ledger(t, test_db) == [("media.image_edit", "fake-cutout-1", CUT)]

    # The same request is the picture already made; another plain look costs nothing more.
    again = (await shoot(t, source)).json()
    assert (again["reused"], again["cost_nanos"], again["version"]["id"]) == (
        True,
        0,
        version["id"],
    )
    warm = await shoot(t, source, look="warm", shape="4:5", seed=5)
    assert warm.status_code == 201, warm.text
    assert (warm.json()["reused"], warm.json()["cost_nanos"]) == (False, 0)
    assert warm.json()["cutout_version_id"] == made["cutout_version_id"]
    assert warm.json()["version"]["generation"]["seed"] == 0
    coloured = await shoot(t, source, look="colour", colour="#0F766E", shape="9:16")
    assert coloured.status_code == 201, coloured.text
    assert coloured.json()["version"]["generation"]["backdrop"] == ["#0f766e", "#0d655f"]
    back = pixels(await bytes_of(t, s3_store, coloured.json()["version"]))
    assert back.size == (768, 1344)
    assert near(back.getpixel((5, 5)), (15, 118, 110))
    assert coloured.json()["version"]["filename"].endswith(".jpg")
    assert len(await ledger(t, test_db)) == 1


@pytest.mark.integration
async def test_a_painted_background_never_repaints_the_product(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    source = await stored(t, test_db, s3_store, photo(), licence=OWNED)
    r = await shoot(t, source, look="marble", shape="4:5", seed=3)
    assert r.status_code == 201, r.text
    made = r.json()
    generation = made["version"]["generation"]
    assert (made["cost_nanos"], made["version"]["cost_nanos"]) == (CUT + PAINT, PAINT)
    assert (generation["provider"], generation["model"], generation["seed"]) == (
        "fake",
        "fake-inpaint-1",
        3,
    )
    assert "marble counter" in generation["prompt"]
    assert made["asset"]["licence"]["licensor"] == "fake (fake-inpaint-1)"
    final = pixels(await bytes_of(t, s3_store, made["version"]))
    assert final.size == (896, 1120)
    # The product is the photo's; the background is the model's, not our neutral canvas.
    assert final.getpixel((448, 560)) == RED
    assert final.getpixel((5, 5)) not in (RED, photo_stage.NEUTRAL)
    assert await ledger(t, test_db) == [
        ("media.image_edit", "fake-cutout-1", CUT),
        ("media.image_edit", "fake-inpaint-1", PAINT),
    ]

    same = (await shoot(t, source, look="marble", shape="4:5", seed=3)).json()
    assert (same["reused"], same["cost_nanos"]) == (True, 0)
    other = await shoot(t, source, look="marble", shape="4:5", seed=4)
    assert (other.json()["reused"], other.json()["cost_nanos"]) == (False, PAINT)
    assert other.json()["version"]["id"] != made["version"]["id"]
    # A limit below the price stops the painting; the cut-out is already kept.
    assert problem(await shoot(t, source, look="wood", max_cost_minor=6)) == (409, "over_budget")
    assert len(await ledger(t, test_db)) == 3


@pytest.mark.integration
async def test_what_is_refused(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    source = await stored(t, test_db, s3_store, photo(), licence=OWNED)
    assert problem(await shoot(t, source, "viewer")) == (403, "forbidden")
    assert problem(await shoot(t, source, look="colour")) == (422, "colour_required")
    assert problem(await shoot(t, source, colour="#112233")) == (422, "colour_not_used")
    assert problem(await shoot(t, source, look="marble", colour="#112233")) == (
        422,
        "colour_not_used",
    )
    assert (await shoot(t, source, look="neon")).status_code == 422
    assert (await shoot(t, source, shape="16:9")).status_code == 422
    assert await ledger(t, test_db) == [("media.image_edit", "fake-cutout-1", CUT)]

    # Whose photo it is comes first.
    unlicensed = await stored(t, test_db, s3_store, photo(colour=(1, 2, 3)))
    refused = await shoot(t, unlicensed)
    assert problem(refused) == (422, "photo_unlicensed")
    assert refused.json()["detail"] == {"licence_state": "missing"}
    # A logo, and a picture made here, are not photos to start from.
    logo = await stored(t, test_db, s3_store, photo(colour=(4, 5, 6)), kind="logo", licence=OWNED)
    assert problem(await shoot(t, logo)) == (422, "photo_unusable")
    made = (await shoot(t, source)).json()
    assert problem(await shoot(t, made["version"]["id"])) == (422, "photo_unusable")
    assert problem(await shoot(t, made["cutout_version_id"])) == (422, "photo_unusable")
    # A photo too narrow for the model is refused before anything is paid.
    narrow = await stored(t, test_db, s3_store, photo((1000, 300), (7, 8, 9)), licence=OWNED)
    assert problem(await shoot(t, narrow)) == (422, "photo_too_narrow")
    assert len(await ledger(t, test_db)) == 1

    # Another organization cannot use this brand's photo.
    other = await team(client, test_db)
    assert problem(await shoot(other, source)) == (404, "not_found")
    assert await ledger(other, test_db) == []

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        await s.execute(
            text(
                "INSERT INTO model_quota (id, organization_id, period, limit_minor, currency,"
                " reason, set_by) VALUES (gen_random_uuid(), :org, 'day', 0, 'USD', 'off',"
                " gen_random_uuid())"
            ),
            {"org": t.org},
        )
    fresh = await stored(t, test_db, s3_store, photo(colour=(9, 9, 9)), licence=OWNED)
    assert problem(await shoot(t, fresh)) == (429, "quota_exceeded")


@pytest.mark.integration
async def test_studio_pictures_are_off_without_a_media_provider(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> None:
    settings = Settings(environment="ci", media_provider="none")
    async for client in make_client(test_db, store=s3_store, scanner=scanner, settings=settings):
        t = await team(client, test_db)
        looks = (await t.call("viewer", "GET", "/photo-shoots/looks")).json()
        assert (looks["available"], looks["cutout_cost_nanos"], looks["currency"]) == (
            False,
            None,
            None,
        )
        assert {look["cost_nanos"] for look in looks["looks"]} == {None}
        assert looks["video_cost_nanos"] is None
        assert looks["video_second_nanos"] == {}
        source = await stored(t, test_db, s3_store, photo(), licence=OWNED)
        assert problem(await shoot(t, source)) == (503, "no_photo_editing")
