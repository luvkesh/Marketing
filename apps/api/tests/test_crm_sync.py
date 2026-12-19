"""CRM sync (growth backlog EG.5 part 2): a person sends the brand's scored leads to its
HubSpot or Zoho CRM as one ``integration.crm_sync`` through the Action Gateway. Only
contacts the brand may email now go, at most 100, matched by email; a contact counts as
synced only with the CRM's id for it; consent is checked again at send time; addresses
never reach the request or the audit log; other organizations never see a sync."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors import registry
from mos.connectors.simulated.crm import SimulatedCrm
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.leads import crm
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


def twin(platform: str) -> SimulatedCrm:
    found = registry.connectors()[platform]
    assert isinstance(found, SimulatedCrm)
    return found


async def lead(t: Team, email: str, method: str = "double_opt_in", **extra: Any) -> str:
    body = {
        "email": email,
        "name": extra.pop("name", "Meera Iyer"),
        "data_realm": extra.pop("data_realm", "demo"),
        "consent": [
            {
                "channel": "email",
                "status": "opted_in",
                "method": method,
                "evidence": "Newsletter box on the checkout page",
                "notice_version": "privacy-2026-01",
                "occurred_at": datetime.now(UTC).isoformat(),
            }
        ],
    }
    made = await t.made("marketer", "POST", "/contacts", body)
    return str(made["id"])


async def send(t: Team, test_db: DbHandles, store: S3ObjectStore, sync_id: str) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        done = await crm.attempt(session, system(t), store, TOKENS, UUID(sync_id))
    return done.status


def sync_body(account: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "integration_account_id": account["id"],
        "idempotency_key": f"crm-{uuid4()}",
        **extra,
    }


async def test_consenting_leads_go_to_the_crm_once_each_verified_by_its_id(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"hub-{uuid4().hex[:8]}"
    hubspot = await connect(t, "simulated_hubspot", ref)
    meera = await lead(t, "meera@example.com")
    refused = await lead(t, "fail+ravi@example.com", name="Ravi")
    signed_up = await lead(t, "asha@example.com", method="form", name="Asha")  # 20 points
    # A live contact never goes to a demo CRM.
    await lead(t, "live@example.com", data_realm="live")

    body = sync_body(hubspot)
    assert problem(await t.call("viewer", "POST", "/crm-syncs", body)) == (403, "forbidden")
    r = await t.call("marketer", "POST", "/crm-syncs", body)
    assert r.status_code == 201, r.text
    sync = r.json()
    assert (sync["status"], sync["records"], sync["min_score"]) == ("queued", 2, 30)
    again = await t.call("marketer", "POST", "/crm-syncs", body)
    assert (again.status_code, again.json()["id"]) == (200, sync["id"])
    busy = await t.call("marketer", "POST", "/crm-syncs", sync_body(hubspot))
    assert problem(busy) == (409, "sync_in_progress")

    assert await send(t, test_db, s3_store, sync["id"]) == "partial"
    detail = await t.made("marketer", "GET", f"/crm-syncs/{sync['id']}", None)
    assert (detail["synced"], detail["failed"]) == (1, 1)
    assert detail["verified_at"] is not None
    by_contact = {c["contact_id"]: c for c in detail["contacts"]}
    assert signed_up not in by_contact
    assert by_contact[meera]["status"] == "synced"
    assert by_contact[meera]["crm_ref"]
    assert (by_contact[refused]["status"], by_contact[refused]["error"]) == (
        "failed",
        "INVALID_EMAIL",
    )
    crm_id, fields = twin("simulated_hubspot").contacts[(ref, "meera@example.com")]
    assert crm_id == by_contact[meera]["crm_ref"]
    assert (fields["firstname"], fields["lastname"], fields["mos_lead_band"]) == (
        "Meera",
        "Iyer",
        "warm",
    )
    assert int(fields["mos_lead_score"]) >= 29
    # A settled sync is not sent again.
    assert await send(t, test_db, s3_store, sync["id"]) == "partial"

    # Addresses stay out of the request and the audit log.
    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = list(
            await session.scalars(
                select(ActionRequest).where(ActionRequest.action_type == "integration.crm_sync")
            )
        )
        events = list(
            await session.scalars(
                select(AuditEvent).where(AuditEvent.action.like("leads.crm_sync.%"))
            )
        )
    assert len(asked) == 1
    assert sorted(asked[0].payload["contact_ids"]) == sorted([meera, refused])
    assert "example.com" not in str(asked[0].payload)
    # One transaction can stamp both events with the same time, so the order is not compared.
    assert sorted(e.action for e in events) == [
        "leads.crm_sync.partial",
        "leads.crm_sync.requested",
    ]
    assert all("example.com" not in str(e.data) for e in events)

    # Everyone who scores goes with a lower bar; nobody left means nothing to send.
    low = await t.call("marketer", "POST", "/crm-syncs", sync_body(hubspot, min_score=0))
    assert low.json()["records"] == 3
    zoho = await connect(t, "simulated_zoho_crm", f"zoho-{uuid4().hex[:8]}")
    none = await t.call("marketer", "POST", "/crm-syncs", sync_body(zoho, min_score=100))
    assert problem(none) == (409, "no_leads_to_sync")


async def test_a_contact_who_stops_agreeing_is_not_sent(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"zoho-{uuid4().hex[:8]}"
    zoho = await connect(t, "simulated_zoho_crm", ref)
    kabir = await lead(t, "kabir@example.com", name="Kabir")
    sync = await t.made("marketer", "POST", "/crm-syncs", sync_body(zoho))
    stop = {
        "channel": "email",
        "status": "opted_out",
        "method": "manual",
        "evidence": "Asked by phone",
    }
    await t.made("marketer", "POST", f"/contacts/{kabir}/consent", stop)
    assert await send(t, test_db, s3_store, sync["id"]) == "failed"
    detail = await t.made("marketer", "GET", f"/crm-syncs/{sync['id']}", None)
    assert detail["contacts"][0]["error"] == crm.NO_CONSENT
    assert (ref, "kabir@example.com") not in twin("simulated_zoho_crm").contacts

    email = await connect(t, "simulated_email", f"mail-{uuid4().hex[:8]}")
    assert problem(await t.call("marketer", "POST", "/crm-syncs", sync_body(email))) == (
        422,
        "not_a_crm",
    )


async def test_other_organizations_never_see_a_sync(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    hubspot = await connect(t, "simulated_hubspot", f"hub-{uuid4().hex[:8]}")
    await lead(t, "neha@example.com", name="Neha")
    sync = await t.made("marketer", "POST", "/crm-syncs", sync_body(hubspot))
    other = await team(client, test_db)
    listed = await other.call("owner", "GET", "/crm-syncs")
    assert listed.json() == []
    assert problem(await other.call("owner", "GET", f"/crm-syncs/{sync['id']}")) == (
        404,
        "not_found",
    )
    theirs = await other.call("owner", "POST", "/crm-syncs", sync_body(hubspot))
    assert problem(theirs) == (404, "not_found")
