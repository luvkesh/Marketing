"""Generated images (backlog 4.2.4 part 2, 4.3.2): a person describes an image; the media
gateway makes it as a new asset version, which goes through the upload checks, records how
it was made and what it cost, and gets a "generated" licence. The same request again
returns that version at no cost."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative import generations
from mos.model_gateway.media import ImageRequest, MediaRoute
from mos.model_gateway.models import ModelUsage
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration
HILLS = {"prompt": "Misty hills at dawn, a small train", "aspect_ratio": "4:5", "seed": 7}


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def generate(t: Team, who: str = "marketer", **fields: Any) -> Any:
    return await t.call(who, "POST", "/assets/generations", {"title": "Hills", **HILLS, **fields})


async def made_images(t: Team, test_db: DbHandles) -> list[ModelUsage]:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        rows = await s.scalars(
            select(ModelUsage).where(
                ModelUsage.task_type == "media.image", ModelUsage.status == "succeeded"
            )
        )
        return list(rows)


async def test_an_image_is_made_checked_licensed_and_never_paid_for_twice(
    t: Team, test_db: DbHandles
) -> None:
    assert problem(await generate(t, "viewer")) == (403, "forbidden")
    r = await generate(t, tags=["Monsoon"])
    assert r.status_code == 201, r.text
    made = r.json()
    assert (made["reused"], made["cost_nanos"], made["currency"]) == (False, 40_000_000, "USD")
    version = made["version"]
    assert (version["origin"], version["version"], version["cost_nanos"]) == (
        "generated",
        1,
        40_000_000,
    )
    key = generations.inputs_hash(
        MediaRoute("fake", "fake-image-1"),
        ImageRequest(**HILLS),  # type: ignore[arg-type]
    )
    assert version["generation"] == {
        "provider": "fake",
        "model": "fake-image-1",
        "prompt": HILLS["prompt"],
        "negative_prompt": None,
        "aspect_ratio": "4:5",
        "seed": 7,
        "output_format": "png",
        "inputs_hash": key,
        "generation_id": version["generation"]["generation_id"],
        "provider_request_id": version["generation"]["provider_request_id"],
        "price_version": 5,
        "currency": "USD",
    }
    # The upload checks ran after the response.
    checked = (await t.call("viewer", "GET", f"/asset-versions/{version['id']}")).json()
    assert (checked["status"], checked["detected_type"], checked["scan_status"]) == (
        "stored",
        "image/png",
        "clean",
    )
    assert (checked["width"], checked["height"]) == (896, 1120)
    asset = (await t.call("viewer", "GET", f"/assets/{made['asset']['id']}")).json()
    assert (asset["kind"], asset["title"], asset["tags"]) == ("image", "Hills", ["monsoon"])
    assert (asset["licence"]["basis"], asset["licence"]["licensor"], asset["licence_state"]) == (
        "generated",
        "fake (fake-image-1)",
        "valid",
    )
    assert asset["current_version"]["id"] == version["id"]

    # The same request again: the same version, nothing made or paid for.
    again = await generate(t, title="Other title")
    assert again.status_code == 201, again.text
    assert (again.json()["reused"], again.json()["cost_nanos"]) == (True, 0)
    assert again.json()["version"]["id"] == version["id"]
    assert len(await made_images(t, test_db)) == 1

    # Another seed for another take, as the asset's next version.
    take = await generate(t, asset_id=made["asset"]["id"], title=None, seed=8)
    assert take.status_code == 201, take.text
    assert (take.json()["version"]["version"], take.json()["reused"]) == (2, False)
    assert len(await made_images(t, test_db)) == 2
    licences = (await t.call("viewer", "GET", f"/assets/{made['asset']['id']}/licences")).json()
    assert len(licences) == 1  # the asset already had its licence

    assert problem(await generate(t, title=None, seed=11)) == (422, "title_required")
    logo = await t.call(
        "owner",
        "POST",
        "/assets",
        {
            "title": "Logo",
            "kind": "logo",
            "filename": "l.png",
            "content_type": "image/png",
            "size_bytes": 1,
        },
    )
    assert logo.status_code == 201, logo.text
    on_logo = await generate(t, asset_id=logo.json()["asset"]["id"], seed=9)
    assert problem(on_logo) == (422, "kind_not_generated")


async def test_refusals_limits_and_no_provider(
    client: AsyncClient,
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    scanner: ScriptedScanner,
) -> None:
    rejected = await generate(t, prompt="Hills [rejected]")
    assert problem(rejected) == (422, "generation_rejected")
    assert problem(await generate(t, prompt="Hills [unavailable]")) == (
        503,
        "generation_unavailable",
    )
    assert problem(await generate(t, max_cost_minor=1)) == (409, "over_budget")
    listed = (await t.call("viewer", "GET", "/assets")).json()
    assert listed == []  # nothing is kept from a refused request
    assert problem(await generate(t, aspect_ratio="4:3")) == (422, "validation_failed")

    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        await s.execute(
            text(
                "INSERT INTO model_quota (id, organization_id, period, limit_minor, currency,"
                " reason, set_by) VALUES (gen_random_uuid(), :org, 'day', 0, 'USD', 'off',"
                " gen_random_uuid())"
            ),
            {"org": t.org},
        )
    assert problem(await generate(t)) == (429, "quota_exceeded")

    none = Settings(environment="ci", media_provider="none")
    async for other in make_client(test_db, store=s3_store, scanner=scanner, settings=none):
        t.client = other
        assert problem(await generate(t)) == (503, "no_media_provider")
    t.client = client

    stranger = new_sub()
    await new_org(client, stranger)
    hidden = await client.post(
        f"{t.base}/assets/generations", json={"title": "x", **HILLS}, headers=auth(stranger)
    )
    assert hidden.status_code in (403, 404)
