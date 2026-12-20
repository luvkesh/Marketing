"""Free stock libraries in the asset library (backlog 4.3.4): a marketer searches, keeps a
photo, video or sound, and it becomes a brand asset that went through the upload checks,
with its licence, credit and source recorded. The same item again returns that asset; a
viewer cannot search or keep; another business never sees it."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative import stock
from mos.creative.stock_twin import StockWorld
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import auth, first_brand, make_client, new_org, new_sub
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration
KEYS = stock.StockKeys(pexels="pexels-key", unsplash="unsplash-key", freesound="freesound-key")


@pytest.fixture
def world() -> StockWorld:
    stock.CACHE.clear()
    return StockWorld()


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner, world: StockWorld
) -> AsyncIterator[AsyncClient]:
    async with world.client() as http:
        async for c in make_client(
            test_db,
            store=s3_store,
            scanner=scanner,
            stock_http=http,
            stock_libraries=stock.libraries(KEYS),
        ):
            yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def keep(t: Team, who: str = "marketer", **body: Any) -> Any:
    return await t.call(who, "POST", "/stock/imports", body)


async def test_sources_and_search(t: Team) -> None:
    sources = (await t.call("viewer", "GET", "/stock/sources")).json()
    assert [(s["name"], s["kinds"]) for s in sources] == [
        ("pexels", ["photo", "video"]),
        ("unsplash", ["photo"]),
        ("openverse", ["photo", "sound"]),
        ("wikimedia", ["photo", "sound"]),
        ("freesound", ["sound"]),
    ]
    assert problem(await t.call("viewer", "GET", "/stock/search?kind=photo&q=tea")) == (
        403,
        "forbidden",
    )
    r = await t.call("marketer", "GET", "/stock/search?kind=sound&q=rain")
    assert r.status_code == 200, r.text
    found = r.json()
    assert {s["source"] for s in found["sources"]} == {"openverse", "wikimedia", "freesound"}
    first = found["items"][0]
    assert (first["source"], first["licence"], first["licence_name"]) == (
        "openverse",
        "cc-by",
        "Creative Commons Attribution (CC BY)",
    )
    assert problem(await t.call("marketer", "GET", "/stock/search?kind=gif&q=x"))[0] == 422


async def test_a_photo_is_kept_checked_licensed_and_never_copied_twice(
    t: Team, world: StockWorld
) -> None:
    assert problem(await keep(t, "viewer", source="pexels", kind="photo", id="2014422")) == (
        403,
        "forbidden",
    )
    r = await keep(t, source="unsplash", kind="photo", id="LBI7cgq3pbM", tags=["Cafe"])
    assert r.status_code == 201, r.text
    made = r.json()
    assert (made["reused"], made["credit"], made["credit_required"]) == (
        False,
        "Photo by Gilbert Kane on Unsplash",
        True,
    )
    assert (made["version"]["origin"], made["version"]["status"]) == ("stock", "verifying")
    # The item was read again by id and its file fetched from Unsplash's image host; the
    # download was reported as the guidelines ask.
    hosts = [(r.url.host, r.url.path) for r in world.seen]
    assert ("api.unsplash.com", "/photos/LBI7cgq3pbM") in hosts
    assert ("images.unsplash.com", "/photo-LBI7cgq3pbM") in hosts
    assert hosts[-1] == ("api.unsplash.com", "/photos/LBI7cgq3pbM/download")

    checked = (await t.call("viewer", "GET", f"/asset-versions/{made['version']['id']}")).json()
    assert (checked["status"], checked["detected_type"], checked["scan_status"]) == (
        "stored",
        "image/jpeg",
        "clean",
    )
    asset = (await t.call("viewer", "GET", f"/assets/{made['asset']['id']}")).json()
    assert (asset["kind"], asset["title"]) == ("image", "man drinking coffee by a window")
    assert asset["tags"] == ["cafe", "stock", "unsplash"]
    licence = asset["licence"]
    assert (licence["basis"], licence["licensor"], licence["reference"]) == (
        "licensed",
        "Gilbert Kane (Unsplash)",
        "stock:unsplash:photo:LBI7cgq3pbM",
    )
    assert licence["terms"] == (
        "Unsplash licence: https://unsplash.com/license\n"
        "Credit: Photo by Gilbert Kane on Unsplash\n"
        "The credit must be shown with the post."
    )
    assert licence["source_url"] == (
        "https://unsplash.com/photos/LBI7cgq3pbM?utm_source=autogrowx&utm_medium=referral"
    )
    assert asset["licence_state"] == "valid"

    calls = len(world.seen)
    again = await keep(t, source="unsplash", kind="photo", id="LBI7cgq3pbM")
    assert again.status_code == 201, again.text
    assert (again.json()["reused"], again.json()["asset"]["id"]) == (True, made["asset"]["id"])
    assert len(world.seen) == calls  # nothing fetched again


async def test_videos_and_sounds_and_public_domain(t: Team, test_db: DbHandles) -> None:
    video = await keep(t, source="pexels", kind="video", id="2499611")
    assert video.status_code == 201, video.text
    sound = await keep(t, source="freesound", kind="sound", id="1234", title="Door")
    assert sound.status_code == 201, sound.text
    commons = await keep(t, source="openverse", kind="photo", id="a3")
    assert commons.status_code == 201, commons.text

    v = (await t.call("viewer", "GET", f"/asset-versions/{video.json()['version']['id']}")).json()
    assert (v["status"], v["detected_type"], v["width"], v["duration_ms"]) == (
        "stored",
        "video/mp4",
        1920,
        5000,
    )
    s = (await t.call("viewer", "GET", f"/asset-versions/{sound.json()['version']['id']}")).json()
    assert (s["status"], s["detected_type"], s["filename"]) == (
        "stored",
        "audio/mpeg",
        "freesound-1234.mp3",
    )
    sound_asset = (await t.call("viewer", "GET", f"/assets/{sound.json()['asset']['id']}")).json()
    assert (sound_asset["kind"], sound_asset["title"]) == ("audio", "Door")
    assert sound_asset["licence"]["licensor"] == "foley_guy (Freesound)"
    pd = (await t.call("viewer", "GET", f"/assets/{commons.json()['asset']['id']}")).json()
    assert (pd["licence"]["basis"], pd["licence"]["reference"]) == (
        "public_domain",
        "stock:openverse:photo:a3",
    )
    sounds = (await t.call("viewer", "GET", "/assets?kind=audio")).json()
    assert [a["id"] for a in sounds] == [sound.json()["asset"]["id"]]

    async with tenant_session(
        OrgContext(UUID(t.org), "system", None), test_db.app_maker
    ) as session:
        actions = (
            await session.scalars(
                text(
                    "SELECT action FROM audit_event WHERE organization_id = :org "
                    "AND action LIKE 'asset_version.stock_copied' ORDER BY seq"
                ),
                {"org": t.org},
            )
        ).all()
    assert len(actions) == 3


async def test_refusals(t: Team, world: StockWorld) -> None:
    cases = [
        ({"source": "getty", "kind": "photo", "id": "1"}, (404, "library_off")),
        ({"source": "unsplash", "kind": "video", "id": "1"}, (422, "kind_not_offered")),
        ({"source": "pexels", "kind": "photo", "id": "../../etc"}, (404, "stock_item_not_found")),
        # Openverse answers that an item is CC BY-SA: never kept.
        ({"source": "openverse", "kind": "photo", "id": "nope!"}, (404, "stock_item_not_found")),
    ]
    for body, expected in cases:
        assert problem(await keep(t, **body)) == expected, body
    world.override["api.pexels.com"] = lambda _r: httpx.Response(429)
    assert problem(await keep(t, source="pexels", kind="photo", id="9")) == (429, "library_busy")
    world.override["api.pexels.com"] = lambda _r: httpx.Response(503)
    assert problem(await keep(t, source="pexels", kind="photo", id="9")) == (
        503,
        "library_unavailable",
    )
    del world.override["api.pexels.com"]
    world.override["images.pexels.com"] = lambda _r: httpx.Response(
        200, content=b"<html>not a picture</html>"
    )
    assert problem(await keep(t, source="pexels", kind="photo", id="9")) == (
        502,
        "stock_file_unusable",
    )


async def test_another_business_never_sees_the_copy(client: AsyncClient, t: Team) -> None:
    made = (await keep(t, source="pexels", kind="photo", id="2014422")).json()
    outsider = new_sub()
    org = await new_org(client, outsider)
    other = await first_brand(client, outsider, org["id"])
    base = f"/api/v1/orgs/{org['id']}/brands/{other}"
    r = await client.get(f"{base}/assets/{made['asset']['id']}", headers=auth(outsider))
    assert r.status_code == 404
    # The same item kept there is that business's own copy.
    theirs = await client.post(
        f"{base}/stock/imports",
        json={"source": "pexels", "kind": "photo", "id": "2014422"},
        headers=auth(outsider),
    )
    assert theirs.status_code == 201, theirs.text
    assert theirs.json()["reused"] is False
    assert theirs.json()["asset"]["id"] != made["asset"]["id"]
    # Their brand route with our ids: refused.
    ours = await client.get(
        f"/api/v1/orgs/{t.org}/brands/{t.brand}/stock/sources", headers=auth(outsider)
    )
    assert ours.status_code in {403, 404}
