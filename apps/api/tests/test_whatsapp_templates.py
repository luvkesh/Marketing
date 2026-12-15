"""WhatsApp message templates (backlog 6.6.1): an approved broadcast becomes a template,
submitted once through the Action Gateway and the connector worker (found by name before
anything is sent again), and the account's sync mirrors Meta's review of every template,
ours and those made in WhatsApp Manager. Only an approved template is sendable."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.connectors import registry
from mos.connectors.simulated.whatsapp import SimulatedWhatsApp
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionExecution, ActionRequest
from mos.integrations.models import IntegrationAccount
from mos.whatsapp import templates
from mos.whatsapp.models import WhatsAppTemplate
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import approved_adaptation, connect
from tests.test_publish_engine import TOKENS

pytestmark = pytest.mark.integration

BROADCAST = {
    "header": "Monsoon fares",
    "text": "Five hill stations within two hours of the city, from 2,499 rupees.",
    "footer": "Reply STOP to stop these messages",
    "buttons": ["Show me fares", "Not now"],
}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def twin() -> SimulatedWhatsApp:
    found = registry.connectors()["simulated_whatsapp"]
    assert isinstance(found, SimulatedWhatsApp)
    return found


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def broadcast(t: Team, test_db: DbHandles, **copy: Any) -> dict[str, Any]:
    return await approved_adaptation(
        t,
        test_db,
        channel="whatsapp",
        format="broadcast",
        copy={**BROADCAST, **copy},
        asset_version_ids=[],
    )


async def submit(
    t: Team,
    adaptation: dict[str, Any],
    account: dict[str, Any],
    who: str = "marketer",
    **extra: Any,
) -> Any:
    body = {
        "account_id": account["id"],
        "adaptation_id": adaptation["id"],
        "name": f"monsoon_{uuid4().hex[:6]}",
        "language": "en",
        "category": "MARKETING",
        **extra,
    }
    return await t.call(who, "POST", "/whatsapp-templates", body)


async def attempt(t: Team, test_db: DbHandles, store: S3ObjectStore, row: dict[str, Any]) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        done = await templates.attempt(session, system(t), store, TOKENS, UUID(row["id"]))
    return done.status


async def sync(t: Team, account: dict[str, Any]) -> Any:
    on = datetime.now(UTC).date().isoformat()
    body = {"resource": "message_templates", "window_start": on, "window_end": on}
    r = await t.call("owner", "POST", f"/integrations/{account['id']}/sync", body)
    assert r.status_code in (200, 201), r.text
    return r.json()


async def listed(t: Team, **query: str) -> dict[str, dict[str, Any]]:
    suffix = "&".join(f"{k}={v}" for k, v in query.items())
    r = await t.call("viewer", "GET", f"/whatsapp-templates?{suffix}")
    assert r.status_code == 200, r.text
    return {row["name"]: row for row in r.json()}


async def test_an_approved_broadcast_is_submitted_once_and_its_review_comes_with_the_sync(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    adaptation = await broadcast(t, test_db)

    assert problem(await submit(t, adaptation, account, "viewer")) == (403, "forbidden")
    r = await submit(t, adaptation, account, name="monsoon_fares")
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["status"], row["sendable"], row["data_realm"]) == ("queued", False, "demo")
    assert row["components"] == [
        {"type": "HEADER", "format": "TEXT", "text": "Monsoon fares"},
        {"type": "BODY", "text": BROADCAST["text"]},
        {"type": "FOOTER", "text": "Reply STOP to stop these messages"},
        {
            "type": "BUTTONS",
            "buttons": [
                {"type": "QUICK_REPLY", "text": "Show me fares"},
                {"type": "QUICK_REPLY", "text": "Not now"},
            ],
        },
    ]
    again = await submit(t, adaptation, account, name="monsoon_fares")
    assert problem(again) == (409, "template_exists")

    assert await attempt(t, test_db, s3_store, row) == "pending"
    assert twin().submissions(ref) == 1
    # Running it again sends nothing more.
    assert await attempt(t, test_db, s3_store, row) == "pending"
    assert twin().submissions(ref) == 1
    r = await t.call("viewer", "GET", f"/whatsapp-templates/{row['id']}")
    pending = r.json()
    assert (pending["status"], pending["platform_status"], pending["attempts"]) == (
        "pending",
        "PENDING",
        1,
    )
    assert pending["platform_ref"]

    await sync(t, account)
    shown = await listed(t, account_id=account["id"])
    assert set(shown) == {"monsoon_fares", "hello_world"}
    ours = shown["monsoon_fares"]
    assert (ours["status"], ours["sendable"], ours["id"]) == ("approved", True, row["id"])
    assert ours["read_at"] is not None
    # Meta's sample, made in WhatsApp Manager, is mirrored with nobody's name on it.
    sample = shown["hello_world"]
    assert (sample["status"], sample["adaptation_id"], sample["requested_by"]) == (
        "approved",
        None,
        None,
    )
    assert (sample["language"], sample["category"]) == ("en_US", "UTILITY")
    assert set(await listed(t, status="approved")) == {"monsoon_fares", "hello_world"}
    assert set(await listed(t, adaptation_id=adaptation["id"])) == {"monsoon_fares"}

    async with tenant_session(system(t), test_db.app_maker) as session:
        request = await session.get(ActionRequest, UUID(row["action_request_id"]))
        assert request is not None
        assert (request.action_type, request.department, request.decision) == (
            "whatsapp.template_submit",
            "organic_social",
            "allow",
        )
        assert request.idempotency_key == f"whatsapp-template:{row['id']}:1"
        assert request.payload["name"] == "monsoon_fares"
        executions = list(
            await session.scalars(
                select(ActionExecution.status)
                .where(ActionExecution.action_request_id == request.id)
                .order_by(ActionExecution.id)
            )
        )
    assert executions == ["succeeded"]


async def test_rejections_pauses_and_deletions_come_from_the_sync(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    adaptation = await broadcast(t, test_db)
    rows = {}
    for name in ("fares_rejectme", "fares_pauseme"):
        r = await submit(t, adaptation, account, name=name)
        assert r.status_code == 201, r.text
        rows[name] = r.json()
        assert await attempt(t, test_db, s3_store, rows[name]) == "pending"

    await sync(t, account)
    shown = await listed(t, account_id=account["id"])
    rejected = shown["fares_rejectme"]
    assert (rejected["status"], rejected["reason"], rejected["sendable"]) == (
        "rejected",
        "INVALID_FORMAT",
        False,
    )
    assert shown["fares_pauseme"]["status"] == "approved"
    await sync(t, account)
    await sync(t, account)
    assert (await listed(t, account_id=account["id"]))["fares_pauseme"]["status"] == "paused"

    # Deleted in WhatsApp Manager: no longer listed, so marked deleted and kept.
    twin().delete(ref, "hello_world")
    await sync(t, account)
    gone = (await listed(t, account_id=account["id"]))["hello_world"]
    assert (gone["status"], gone["reason"]) == ("deleted", "No longer listed by WhatsApp.")
    # A rejected template's name stays taken: Meta keeps it.
    again = await submit(t, adaptation, account, name="fares_rejectme")
    assert problem(again) == (409, "template_exists")


async def test_a_lost_answer_is_found_before_anything_is_sent_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}:lost"
    account = await connect(t, "simulated_whatsapp", ref)
    row = (await submit(t, await broadcast(t, test_db), account)).json()
    assert await attempt(t, test_db, s3_store, row) == "unknown"
    shown = (await t.call("viewer", "GET", f"/whatsapp-templates/{row['id']}")).json()
    assert shown["reason"].startswith("Outcome unknown")
    status = await attempt(t, test_db, s3_store, row)
    shown = (await t.call("viewer", "GET", f"/whatsapp-templates/{row['id']}")).json()
    assert status == "pending", shown["reason"]
    assert twin().submissions(ref) == 1


async def test_an_expired_sign_in_fails_the_submission(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    row = (await submit(t, await broadcast(t, test_db), account)).json()
    async with tenant_session(system(t), test_db.app_maker) as session:
        found = await session.get(IntegrationAccount, UUID(account["id"]))
        assert found is not None
        found.account_ref = f"{ref}:auth_expired"
    assert await attempt(t, test_db, s3_store, row) == "failed"
    shown = (await t.call("viewer", "GET", f"/whatsapp-templates/{row['id']}")).json()
    assert "sign-in expired" in shown["reason"]
    assert twin().submissions(ref) == 0
    r = await submit(t, await broadcast(t, test_db), account, name=shown["name"])
    assert problem(r) == (409, "account_not_connected")
    # Reconnected, the name of the one that failed is free for another try.
    async with tenant_session(system(t), test_db.app_maker) as session:
        found = await session.get(IntegrationAccount, UUID(account["id"]))
        assert found is not None
        (found.account_ref, found.status) = (ref, "connected")
    r = await submit(t, await broadcast(t, test_db), account, name=shown["name"])
    assert r.status_code == 201, r.text


async def test_what_cannot_become_a_template_is_refused(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    adaptation = await broadcast(t, test_db)
    assert problem(await submit(t, adaptation, account, name="Monsoon Fares")) == (
        422,
        "invalid_name",
    )
    assert problem(await submit(t, adaptation, account, language="english")) == (
        422,
        "invalid_language",
    )
    r = await submit(t, adaptation, account, category="AUTHENTICATION")
    assert r.status_code == 422
    variables = await broadcast(t, test_db, text="Hello {{1}}, fares from 2,499 rupees.")
    assert problem(await submit(t, variables, account)) == (422, "variables_not_built")
    email = await approved_adaptation(
        t,
        test_db,
        channel="email",
        format="newsletter",
        copy={"subject": "Fares", "preheader": "Rain", "text": "Hill stations."},
        asset_version_ids=[],
    )
    assert problem(await submit(t, email, account)) == (422, "not_a_broadcast")
    instagram = await connect(t, "simulated_instagram", f"ig-{uuid4().hex[:8]}")
    assert problem(await submit(t, adaptation, instagram)) == (422, "not_whatsapp")
    with_media = await approved_adaptation(
        t, test_db, channel="whatsapp", format="broadcast", copy=BROADCAST
    )
    assert problem(await submit(t, with_media, account)) == (422, "media_not_built")


async def test_another_organization_sees_no_template(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    row = (await submit(t, await broadcast(t, test_db), account)).json()
    other = await team(client, test_db)
    r = await other.call("viewer", "GET", f"/whatsapp-templates/{row['id']}")
    assert problem(r) == (404, "not_found")
    assert (await other.call("viewer", "GET", "/whatsapp-templates")).json() == []
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert await session.get(WhatsAppTemplate, UUID(row["id"])) is None
