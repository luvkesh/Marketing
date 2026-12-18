"""Ad accounts a company gives in the guided setup (backlog 1.4.6): identifiers only."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from mos.api.bi_schemas import AdAccountDetailIn
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of


def test_ids_are_cleaned_and_checked_per_platform() -> None:
    meta = AdAccountDetailIn(platform="meta_ads", account_ref=" act_1234567890 ", manager_ref="")
    assert (meta.account_ref, meta.manager_ref) == ("1234567890", None)
    google = AdAccountDetailIn(
        platform="google_ads", account_ref="123-456-7890", manager_ref="987 654 3210"
    )
    assert (google.account_ref, google.manager_ref) == ("1234567890", "9876543210")
    for platform, ref in (
        ("google_ads", "12345"),
        ("meta_ads", "abc123"),
        ("meta_ads", "12"),
    ):
        with pytest.raises(ValidationError):
            AdAccountDetailIn(platform=platform, account_ref=ref)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_ad_account_details_are_saved_audited_and_isolated(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    base = f"/api/v1/orgs/{org['id']}/brands/{brand}/ad-account-details"
    h = auth(owner)

    made = await client.post(
        base,
        json={"platform": "google_ads", "account_ref": "123-456-7890", "currency": "INR"},
        headers=h,
    )
    assert made.status_code == 201, made.text
    detail = made.json()
    assert detail["account_ref"] == "1234567890"
    again = await client.post(
        base, json={"platform": "google_ads", "account_ref": "1234567890"}, headers=h
    )
    assert again.status_code == 409
    bad = await client.post(base, json={"platform": "google_ads", "account_ref": "42"}, headers=h)
    assert bad.status_code == 422
    meta = await client.post(
        base,
        json={"platform": "meta_ads", "account_ref": "act_555666777", "manager_ref": "1122334455"},
        headers=h,
    )
    assert meta.status_code == 201
    listed = (await client.get(base, headers=h)).json()
    assert [d["platform"] for d in listed] == ["google_ads", "meta_ads"]

    # A viewer reads them but cannot change them.
    viewer, _ = await add_member(
        test_db, UUID(org["id"]), await user_id_of(client, owner), "viewer"
    )
    assert (await client.get(base, headers=auth(viewer))).status_code == 200
    refused = await client.post(
        base, json={"platform": "meta_ads", "account_ref": "99999"}, headers=auth(viewer)
    )
    assert refused.status_code == 403

    # Another organization sees none of them and cannot change one by its id.
    other = new_sub()
    other_org = await new_org(client, other)
    other_brand = await first_brand(client, other, other_org["id"])
    other_base = f"/api/v1/orgs/{other_org['id']}/brands/{other_brand}/ad-account-details"
    assert (await client.get(other_base, headers=auth(other))).json() == []
    moved = await client.put(
        f"{other_base}/{detail['id']}",
        json={"platform": "google_ads", "account_ref": "1234567890"},
        headers=auth(other),
    )
    assert moved.status_code == 404
    assert (await client.get(base, headers=auth(other))).status_code in (403, 404)

    gone = await client.delete(f"{base}/{meta.json()['id']}", headers=h)
    assert gone.status_code == 204
    ctx = OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=UUID(org["id"]))
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("ad_account_detail.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "ad_account_detail.created",
        "ad_account_detail.created",
        "ad_account_detail.deleted",
    ]
