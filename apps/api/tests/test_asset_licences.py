"""Asset licences (backlog 4.3.1): each asset's terms, append-only, and whether its licence
is valid, expiring, expired, not started or missing today in the brand's time zone."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative import licences
from mos.creative.models import AssetLicense
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration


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


async def new_asset(client: AsyncClient, b: dict[str, str], title: str = "Beach banner") -> str:
    """An asset whose first version is still awaiting its upload; licences need no file."""
    r = await client.post(
        f"{b['base']}/assets",
        json={
            "title": title,
            "filename": "banner.png",
            "content_type": "image/png",
            "size_bytes": 100,
        },
        headers=auth(b["owner"]),
    )
    assert r.status_code == 201, r.text
    asset_id: str = r.json()["asset"]["id"]
    return asset_id


async def license_it(
    client: AsyncClient, b: dict[str, str], asset_id: str, **terms: Any
) -> dict[str, Any]:
    r = await client.post(
        f"{b['base']}/assets/{asset_id}/licences", json=terms, headers=auth(b["owner"])
    )
    assert r.status_code == 201, r.text
    licence: dict[str, Any] = r.json()
    return licence


def stock(expires_on: date | None = None, starts_on: date | None = None) -> dict[str, Any]:
    return {
        "basis": "licensed",
        "licensor": "Stock Library Ltd",
        "terms": "Royalty free, web and social, no resale.",
        "scope": "Web and social in India",
        "source_url": "https://stock.example/licence/123",
        "reference": "INV-123",
        "starts_on": starts_on.isoformat() if starts_on else None,
        "expires_on": expires_on.isoformat() if expires_on else None,
    }


def _licence(expires_on: date | None = None, starts_on: date | None = None) -> AssetLicense:
    return AssetLicense(basis="licensed", starts_on=starts_on, expires_on=expires_on)


# --- pure parts ----------------------------------------------------------------------------


def test_the_state_counts_whole_days() -> None:
    on = date(2027, 3, 1)
    assert licences.state(None, on) == "missing"
    assert licences.state(_licence(), on) == "valid"
    assert licences.state(_licence(on - timedelta(1)), on) == "expired"
    assert licences.state(_licence(on), on) == "expiring"  # the last day still counts
    assert licences.state(_licence(on + timedelta(licences.EXPIRING_DAYS)), on) == "expiring"
    assert licences.state(_licence(on + timedelta(licences.EXPIRING_DAYS + 1)), on) == "valid"
    assert licences.state(_licence(None, on + timedelta(1)), on) == "not_started"
    assert licences.state(_licence(None, on), on) == "valid"


# --- through the API -----------------------------------------------------------------------


async def test_a_licence_is_recorded_replaced_and_kept(
    client: AsyncClient, test_db: DbHandles, brand: dict[str, str]
) -> None:
    b = brand
    asset_id = await new_asset(client, b)
    got = await client.get(f"{b['base']}/assets/{asset_id}", headers=auth(b["owner"]))
    assert got.json()["licence"] is None
    assert got.json()["licence_state"] == "missing"

    today = datetime.now(UTC).astimezone(ZoneInfo("Asia/Kolkata")).date()
    first = await license_it(client, b, asset_id, **stock(today + timedelta(10)))
    assert first["licensor"] == "Stock Library Ltd"
    got = await client.get(f"{b['base']}/assets/{asset_id}", headers=auth(b["owner"]))
    assert got.json()["licence"]["id"] == first["id"]
    assert got.json()["licence_state"] == "expiring"

    second = await license_it(
        client, b, asset_id, basis="owned", scope="  Shot by our   team  ", licensor="  "
    )
    assert second["licensor"] is None  # blank means not given
    assert second["scope"] == "Shot by our   team"
    got = await client.get(f"{b['base']}/assets/{asset_id}", headers=auth(b["owner"]))
    assert got.json()["licence"]["id"] == second["id"]
    assert got.json()["licence_state"] == "valid"
    history = await client.get(f"{b['base']}/assets/{asset_id}/licences", headers=auth(b["owner"]))
    assert [x["id"] for x in history.json()] == [second["id"], first["id"]]

    async with tenant_session(
        OrgContext(UUID(b["org"]), "system", None), test_db.app_maker
    ) as session:
        events = (
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "asset_license.recorded")
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert [e.entity_id for e in events] == [UUID(first["id"]), UUID(second["id"])]
    assert events[0].data["expires_on"] == (today + timedelta(10)).isoformat()


async def test_licences_say_who_licenses_on_what_terms(
    client: AsyncClient, brand: dict[str, str]
) -> None:
    b = brand
    asset_id = await new_asset(client, b)
    url = f"{b['base']}/assets/{asset_id}/licences"
    cases: list[tuple[dict[str, Any], int, str | None]] = [
        ({"basis": "licensed", "terms": "Web only."}, 422, "licensor_required"),
        ({"basis": "generated"}, 422, "licensor_required"),
        ({"basis": "licensed", "licensor": "Stock Library Ltd"}, 422, "terms_required"),
        (
            {"basis": "owned", "starts_on": "2027-02-01", "expires_on": "2027-01-31"},
            422,
            "dates_out_of_order",
        ),
        ({"basis": "owned", "source_url": "javascript:alert(1)"}, 422, None),
        ({"basis": "borrowed"}, 422, None),
        ({"basis": "owned", "notes": "x"}, 422, None),
    ]
    for body, status, code in cases:
        r = await client.post(url, json=body, headers=auth(b["owner"]))
        assert r.status_code == status, (body, r.text)
        if code:
            assert r.json()["code"] == code, body
    generated = await client.post(
        url, json={"basis": "generated", "licensor": "Image provider"}, headers=auth(b["owner"])
    )
    assert generated.status_code == 201
    missing = await client.post(
        f"{b['base']}/assets/{UUID(int=1)}/licences",
        json={"basis": "owned"},
        headers=auth(b["owner"]),
    )
    assert missing.status_code == 404


async def test_the_library_filters_by_licence(client: AsyncClient, brand: dict[str, str]) -> None:
    b = brand
    today = datetime.now(UTC).astimezone(ZoneInfo("Asia/Kolkata")).date()
    names = {
        "missing": await new_asset(client, b, "No licence"),
        "expired": await new_asset(client, b, "Old stock"),
        "expiring": await new_asset(client, b, "Ending soon"),
        "valid": await new_asset(client, b, "Ours"),
        "not_started": await new_asset(client, b, "Next season"),
        "renewed": await new_asset(client, b, "Renewed stock"),
    }
    await license_it(client, b, names["expired"], **stock(today - timedelta(1)))
    await license_it(client, b, names["expiring"], **stock(today + timedelta(3)))
    await license_it(client, b, names["valid"], basis="owned")
    await license_it(client, b, names["not_started"], **stock(None, today + timedelta(5)))
    # Only the newest licence counts: this one expired, then was renewed.
    await license_it(client, b, names["renewed"], **stock(today - timedelta(5)))
    await license_it(client, b, names["renewed"], **stock(today + timedelta(365)))

    expected = {
        "missing": {names["missing"]},
        "expired": {names["expired"]},
        "expiring": {names["expiring"]},
        "valid": {names["valid"], names["renewed"]},
        "not_started": {names["not_started"]},
    }
    for state, ids in expected.items():
        r = await client.get(f"{b['base']}/assets?licence={state}", headers=auth(b["owner"]))
        assert r.status_code == 200, r.text
        assert {a["id"] for a in r.json()} == ids, state
        assert {a["licence_state"] for a in r.json()} == {state}
    everything = await client.get(f"{b['base']}/assets", headers=auth(b["owner"]))
    assert len(everything.json()) == len(names)
    bad = await client.get(f"{b['base']}/assets?licence=lapsed", headers=auth(b["owner"]))
    assert bad.status_code == 422


async def test_today_is_the_brands_today(client: AsyncClient, brand: dict[str, str]) -> None:
    """The same last day has passed for a brand at UTC+14 but not for one at UTC-11; their
    dates are always at least a day apart."""
    b = brand
    zoned: list[dict[str, str]] = []
    for zone in ("Pacific/Pago_Pago", "Pacific/Kiritimati"):
        r = await client.post(
            f"/api/v1/orgs/{b['org']}/brands",
            json={"name": zone, "timezone": zone},
            headers=auth(b["owner"]),
        )
        assert r.status_code == 201, r.text
        brand_id = r.json()["id"]
        zoned.append(b | {"brand": brand_id, "base": f"/api/v1/orgs/{b['org']}/brands/{brand_id}"})
    last_day = datetime.now(UTC).astimezone(ZoneInfo("Pacific/Pago_Pago")).date()
    states = []
    for target in zoned:
        asset_id = await new_asset(client, target)
        await license_it(client, target, asset_id, **stock(last_day))
        got = await client.get(f"{target['base']}/assets/{asset_id}", headers=auth(b["owner"]))
        states.append(got.json()["licence_state"])
    assert states == ["expiring", "expired"]


async def test_viewers_read_licences_and_other_organizations_see_nothing(
    client: AsyncClient, test_db: DbHandles, brand: dict[str, str]
) -> None:
    b = brand
    asset_id = await new_asset(client, b)
    await license_it(client, b, asset_id, basis="owned")
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    marketer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "marketer")
    url = f"{b['base']}/assets/{asset_id}/licences"
    assert (await client.get(url, headers=auth(viewer))).status_code == 200
    denied = await client.post(url, json={"basis": "owned"}, headers=auth(viewer))
    assert denied.status_code == 403
    allowed = await client.post(url, json={"basis": "owned"}, headers=auth(marketer))
    assert allowed.status_code == 201

    other_owner = new_sub()
    other_org = await new_org(client, other_owner)
    other_brand = await first_brand(client, other_owner, other_org["id"])
    other = f"/api/v1/orgs/{other_org['id']}/brands/{other_brand}/assets/{asset_id}/licences"
    assert (await client.get(other, headers=auth(other_owner))).status_code == 404
    hidden = await client.post(other, json={"basis": "owned"}, headers=auth(other_owner))
    assert hidden.status_code == 404
    listed = await client.get(
        f"/api/v1/orgs/{other_org['id']}/brands/{other_brand}/assets?licence=valid",
        headers=auth(other_owner),
    )
    assert listed.json() == []


async def test_the_database_keeps_licences_append_only(
    client: AsyncClient, test_db: DbHandles, brand: dict[str, str]
) -> None:
    b = brand
    asset_id = await new_asset(client, b)
    licence = await license_it(client, b, asset_id, **stock())
    ctx = OrgContext(UUID(b["org"]), "system", None)
    for statement in (
        "UPDATE asset_license SET expires_on = '2099-01-01' WHERE id = :id",
        "DELETE FROM asset_license WHERE id = :id",
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement), {"id": licence["id"]})
    for values in (
        "'licensed', NULL, 'terms'",  # a licence names its licensor
        "'licensed', 'Stock Library Ltd', NULL",  # and its terms
        "'borrowed', NULL, NULL",
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(
                    text(
                        "INSERT INTO asset_license (id, organization_id, brand_id, asset_id,"  # noqa: S608
                        f" basis, licensor, terms, created_by_type) VALUES (gen_random_uuid(),"
                        f" :org, :brand, :asset, {values}, 'system')"
                    ),
                    {"org": b["org"], "brand": b["brand"], "asset": asset_id},
                )
