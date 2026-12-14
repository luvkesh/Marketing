"""Brand templates part 2 (backlog 4.2.3, 4.3.2): layouts kept as template asset versions,
and renders that fill their slots with the brand's texts, images and logo, drawn once per
set of inputs, checked like uploads, licensed from their inputs."""

import hashlib
import io
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import text

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative import assets
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration

LAYOUT: dict[str, Any] = {
    "width": 400,
    "height": 500,
    "background": "#ffffff",
    "slots": [
        {"kind": "image", "name": "photo", "x": 0, "y": 0, "w": 400, "h": 300},
        {
            "kind": "text",
            "name": "headline",
            "x": 20,
            "y": 310,
            "w": 360,
            "h": 120,
            "size": 28,
            "colour": "#111111",
        },
        {"kind": "logo", "x": 320, "y": 440, "w": 60, "h": 40},
    ],
}


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def png(colour: tuple[int, int, int], size: tuple[int, int] = (300, 200)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


async def stored(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    data: bytes,
    *,
    kind: str = "image",
    licence: dict[str, Any] | None = None,
) -> str:
    """An asset version whose bytes are in storage and that the checks have kept."""
    r = await t.call(
        "owner",
        "POST",
        "/assets",
        {
            "title": kind.title(),
            "kind": kind,
            "filename": "p.png",
            "content_type": "image/png",
            "size_bytes": len(data),
        },
    )
    assert r.status_code == 201, r.text
    asset_id, version_id = r.json()["asset"]["id"], r.json()["version"]["id"]
    key = assets.storage_key(UUID(t.org), UUID(t.brand), UUID(asset_id), UUID(version_id))
    await store.put_once(key, data, "image/png")
    with Image.open(io.BytesIO(data)) as picture:
        width, height = picture.size
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        await s.execute(
            text(
                "UPDATE asset_version SET status = 'stored', scan_status = 'clean', sha256 = :sha,"
                " detected_type = 'image/png', width = :w, height = :h WHERE id = :id"
            ),
            {"sha": hashlib.sha256(data).hexdigest(), "w": width, "h": height, "id": version_id},
        )
    if licence is not None:
        recorded = await t.call("owner", "POST", f"/assets/{asset_id}/licences", licence)
        assert recorded.status_code == 201, recorded.text
    return str(version_id)


async def save(t: Team, who: str = "marketer", **fields: Any) -> Any:
    return await t.call(who, "POST", "/assets/templates", {"title": "Offer card", **fields})


async def render(t: Team, template: str, photo: str, logo: str, **fields: Any) -> Any:
    body = {
        "template_version_id": template,
        "title": "Goa offer",
        "texts": {"headline": "Monsoon fares to Goa"},
        "images": {"photo": photo, "logo": logo},
        **fields,
    }
    return await t.call("marketer", "POST", "/assets/renders", body)


async def test_layouts_are_kept_as_template_versions(t: Team) -> None:
    assert problem(await save(t, "viewer", layout=LAYOUT)) == (403, "forbidden")
    first = await save(t, layout=LAYOUT, tags=["Offers"])
    assert first.status_code == 201, first.text
    made = first.json()
    version = made["version"]
    assert (made["reused"], made["asset"]["kind"], made["asset"]["tags"]) == (
        False,
        "template",
        ["offers"],
    )
    assert (version["status"], version["detected_type"], version["width"], version["height"]) == (
        "stored",
        "application/json",
        400,
        500,
    )
    read = await t.call("viewer", "GET", f"/asset-versions/{version['id']}/layout")
    assert read.status_code == 200, read.text
    assert read.json()["slots"][1]["name"] == "headline"
    assert read.json()["slots"][2]["name"] == "logo"

    # The same layout again is the version already kept.
    again = await save(t, layout=LAYOUT, title="Copy")
    assert (again.json()["reused"], again.json()["version"]["id"]) == (True, version["id"])
    # An edit is the template's next version.
    edited = {**LAYOUT, "background": "#f5f0e6"}
    second = await save(t, layout=edited, asset_id=made["asset"]["id"], title=None)
    assert second.status_code == 201, second.text
    assert (second.json()["version"]["version"], second.json()["asset"]["id"]) == (
        2,
        made["asset"]["id"],
    )

    assert problem(await save(t, layout={**LAYOUT, "background": "#fff0e6"}, title=" ")) == (
        422,
        "title_required",
    )
    outside = {**LAYOUT, "slots": [{**LAYOUT["slots"][0], "w": 401}]}
    assert problem(await save(t, layout=outside)) == (422, "validation_failed")
    photo = await t.call(
        "owner",
        "POST",
        "/assets",
        {"title": "P", "filename": "p.png", "content_type": "image/png", "size_bytes": 1},
    )
    fresh = {**LAYOUT, "background": "#000000"}
    on_photo = await save(t, layout=fresh, asset_id=photo.json()["asset"]["id"])
    assert problem(on_photo) == (422, "not_a_template")
    not_a_template = await t.call(
        "viewer", "GET", f"/asset-versions/{photo.json()['version']['id']}/layout"
    )
    assert not_a_template.status_code == 404


async def test_a_render_is_drawn_once_checked_and_licensed_from_its_inputs(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    template = (await save(t, layout=LAYOUT)).json()["version"]["id"]
    stock = {
        "basis": "licensed",
        "licensor": "Stock library",
        "terms": "Web and social, India",
        "expires_on": "2030-01-31",
    }
    photo = await stored(t, test_db, s3_store, png((30, 90, 160)), licence=stock)
    logo = await stored(
        t, test_db, s3_store, png((200, 20, 20), (120, 40)), kind="logo", licence={"basis": "owned"}
    )

    r = await render(t, template, photo, logo, tags=["Goa"])
    assert r.status_code == 201, r.text
    made = r.json()
    version = made["version"]
    assert (made["reused"], made["findings"], version["origin"], version["cost_nanos"]) == (
        False,
        [],
        "rendered",
        0,
    )
    generation = version["generation"]
    assert generation["template_version_id"] == template
    assert generation["texts"] == {"headline": "Monsoon fares to Goa"}
    assert generation["images"] == {"logo": logo, "photo": photo}
    assert (generation["logo"], generation["findings"]) == (True, [])
    # The upload checks ran after the response.
    checked = (await t.call("viewer", "GET", f"/asset-versions/{version['id']}")).json()
    assert (checked["status"], checked["detected_type"], checked["scan_status"]) == (
        "stored",
        "image/png",
        "clean",
    )
    assert (checked["width"], checked["height"]) == (400, 500)
    asset = (await t.call("viewer", "GET", f"/assets/{made['asset']['id']}")).json()
    assert (asset["kind"], asset["title"], asset["tags"]) == ("image", "Goa offer", ["goa"])
    licence = asset["licence"]
    assert (licence["basis"], licence["expires_on"], asset["licence_state"]) == (
        "owned",
        "2030-01-31",
        "valid",
    )
    assert "Offer card" in licence["terms"]
    # The editable source is kept next to it.
    key = assets.storage_key(
        UUID(t.org), UUID(t.brand), UUID(made["asset"]["id"]), UUID(version["id"])
    )
    source = await s3_store.read(key.removesuffix("/original") + "/source.json", 1_000_000)
    assert b'"headline": "Monsoon fares to Goa"' in source

    # The same inputs: the same render, nothing drawn.
    again = await render(t, template, photo, logo, title="Another title")
    assert again.status_code == 201, again.text
    assert (again.json()["reused"], again.json()["version"]["id"]) == (True, version["id"])
    jpeg = await render(t, template, photo, logo, output_format="jpeg")
    assert jpeg.status_code == 201, jpeg.text
    assert jpeg.json()["reused"] is False
    assert jpeg.json()["version"]["declared_type"] == "image/jpeg"
    jpeg_id = jpeg.json()["version"]["id"]
    assert (await t.call("viewer", "GET", f"/asset-versions/{jpeg_id}")).json()[
        "detected_type"
    ] == "image/jpeg"
    other = await render(t, template, photo, logo, texts={"headline": "Winter fares to Goa"})
    assert (other.json()["reused"], other.json()["asset"]["id"] != made["asset"]["id"]) == (
        False,
        True,
    )

    # Pale text is drawn, with a finding for QA.
    pale_layout = {
        **LAYOUT,
        "slots": [
            LAYOUT["slots"][0],
            {**LAYOUT["slots"][1], "colour": "#eeeeee"},
            LAYOUT["slots"][2],
        ],
    }
    pale_template = (await save(t, layout=pale_layout)).json()["version"]["id"]
    pale = await render(t, pale_template, photo, logo)
    assert pale.status_code == 201, pale.text
    assert pale.json()["findings"][0]["slot"] == "headline"
    assert pale.json()["findings"][0]["rule"].startswith("Text contrast 1.1:1 is below 3.0:1")
    assert pale.json()["version"]["generation"]["findings"] == pale.json()["findings"]


async def test_inputs_that_cannot_be_used_refuse_the_render(
    client: AsyncClient, t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    template = (await save(t, layout=LAYOUT)).json()["version"]["id"]
    owned = {"basis": "owned"}
    photo = await stored(t, test_db, s3_store, png((30, 90, 160)), licence=owned)
    logo = await stored(
        t, test_db, s3_store, png((200, 20, 20), (120, 40)), kind="logo", licence=owned
    )
    unlicensed = await stored(t, test_db, s3_store, png((10, 10, 10)))
    expired = await stored(
        t,
        test_db,
        s3_store,
        png((20, 20, 20)),
        licence={"basis": "licensed", "licensor": "L", "terms": "T", "expires_on": "2020-01-01"},
    )

    unknown = await render(t, template, photo, logo, texts={"subhead": "x"})
    assert problem(unknown) == (422, "inputs_invalid")
    assert {(d["slot"], d["rule"]) for d in unknown.json()["detail"]} == {
        ("subhead", "No text slot of that name"),
        ("headline", "Required text missing"),
    }
    swapped = await render(t, template, logo, photo)
    assert problem(swapped) == (422, "inputs_unusable")
    assert swapped.json()["detail"] == [
        {"slot": "photo", "rule": "The slot takes an image"},
        {"slot": "logo", "rule": "The slot takes a logo"},
    ]
    for version, state in ((unlicensed, "missing"), (expired, "expired")):
        refused = await render(t, template, version, logo)
        assert problem(refused) == (422, "inputs_unusable")
        assert refused.json()["detail"] == [{"slot": "photo", "rule": f"Licence {state} today"}]
    gone = await render(t, template, str(UUID(int=7)), logo)
    assert gone.json()["detail"] == [
        {"slot": "photo", "rule": "No such asset version for this brand"}
    ]
    long = " ".join(["Monsoon"] * 40)
    overflow = await render(t, template, photo, logo, texts={"headline": long})
    assert problem(overflow) == (422, "text_overflow")
    assert overflow.json()["detail"][0]["slot"] == "headline"
    assert problem(await render(t, photo, photo, logo)) == (404, "not_found")
    viewer = await t.call(
        "viewer",
        "POST",
        "/assets/renders",
        {"template_version_id": template, "title": "x", "images": {}},
    )
    assert problem(viewer) == (403, "forbidden")
    listed = (await t.call("viewer", "GET", "/assets?kind=image")).json()
    assert {a["title"] for a in listed} == {"Image"}  # nothing kept from a refusal

    # Another organization sees neither the template nor the images.
    stranger = new_sub()
    other = await new_org(client, stranger)
    _ = other
    hidden = await client.post(
        f"{t.base}/assets/renders",
        json={"template_version_id": template, "title": "x", "images": {"photo": photo}},
        headers=auth(stranger),
    )
    assert hidden.status_code in (403, 404)
