"""Usage meters (backlog 9.2.1): ``usage_meter@1`` per organization and calendar month (UTC)
from the ledgers alone; a closed month's statement is reproduced exactly by recomputing it
from the ledgers (P9 exit 3); an open month cannot be closed; demo and live are counted
separately; nothing crosses organizations."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.billing import usage
from mos.billing.models import UsageStatement
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.iam.permissions import permissions_for
from mos.measurement.values import MetricValue
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_ad_launch import budget
from tests.test_api_governance import Org
from tests.test_calendar import Team, problem, team
from tests.test_connector_sync import connect as connect_social
from tests.test_connector_sync import make_org, sync
from tests.test_cost_attribution import an_unattributed_call
from tests.test_email_campaigns import ask as mail_ask
from tests.test_email_campaigns import campaign, email_adaptation
from tests.test_email_campaigns import contact as email_contact
from tests.test_email_campaigns import until_done as mail_until_done
from tests.test_publications import connect
from tests.test_publish_engine import attempt as publish_attempt
from tests.test_publish_engine import scheduled
from tests.test_whatsapp_broadcasts import ask as wa_ask
from tests.test_whatsapp_broadcasts import contact as wa_contact
from tests.test_whatsapp_broadcasts import draft, opt_in, ready
from tests.test_whatsapp_broadcasts import until_done as wa_until_done

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def owner_ctx(org_id: UUID, owner_id: UUID) -> OrgContext:
    return OrgContext(
        org_id=org_id,
        actor_type="user",
        actor_id=owner_id,
        user_id=owner_id,
        role="owner",
        permissions=permissions_for("owner"),
    )


def figure(
    figures: list[Any], kpi: str, realm: str | None = None, currency: str | None = None
) -> Any:
    def get(f: Any, key: str) -> Any:
        return f[key] if isinstance(f, dict) else getattr(f, key)

    (found,) = [
        f
        for f in figures
        if get(f, "kpi") == kpi
        and (realm is None or get(f, "data_realm") == realm)
        and (currency is None or get(f, "currency") == currency)
    ]
    return found


async def computed(test_db: DbHandles, ctx: OrgContext, month: usage.Month) -> usage.Usage:
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await usage.compute(session, ctx, month)


async def busy_month(client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore) -> Team:
    """An organization that published, emailed, messaged, synced and called a model."""
    t = await team(client, test_db)
    # A verified post.
    pub = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}")
    assert (await publish_attempt(t, test_db, s3_store, pub)).status == "published"
    # Two emails.
    account = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    for name in ("asha", "ravi"):
        await email_contact(t, f"{name}@example.test")
    mail = await campaign(t, await email_adaptation(t, test_db), account)
    r = await mail_ask(t, mail)
    assert r.status_code == 202, r.text
    assert await mail_until_done(t, test_db, s3_store, mail) == "sent"
    # One WhatsApp message.
    _, template = await ready(t, test_db, s3_store)
    await budget(t, test_db)
    await wa_contact(t, "+919876500001", opt_in())
    r = await draft(t, template)
    assert r.status_code == 201, r.text
    wa = r.json()
    r = await wa_ask(t, wa)
    assert r.status_code == 202, r.text
    assert await wa_until_done(t, test_db, s3_store, wa) == "sent"
    # Synced observations (demo) and a model call.
    org = Org(
        t.subs["owner"], UUID(t.org), UUID(t.brand), await user_id_of(client, t.subs["owner"])
    )
    today = datetime.now(UTC).date()
    social = await connect_social(client, org)
    r = await sync(client, org, social, str(today - timedelta(days=2)), str(today))
    assert r.status_code in (200, 201, 202), r.text
    await an_unattributed_call(test_db, org)
    return t


async def test_a_closed_month_recomputes_to_its_statement(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t = await busy_month(client, test_db, s3_store)
    owner_id = await user_id_of(client, t.subs["owner"])
    ctx = owner_ctx(UUID(t.org), owner_id)
    # A seat whose membership changed in the month (an audited change) and one removed in it.
    members = (
        await client.get(f"/api/v1/orgs/{t.org}/members", headers=auth(t.subs["owner"]))
    ).json()
    by_role = {m["role"]: m["id"] for m in members}
    for role, change in (("viewer", {"role": "analyst"}), ("approver", {"status": "revoked"})):
        r = await client.patch(
            f"/api/v1/orgs/{t.org}/members/{by_role[role]}",
            json=change,
            headers=auth(t.subs["owner"], mfa=True),
        )
        assert r.status_code == 200, r.text

    month = usage.Month.of(datetime.now(UTC))
    first = await computed(test_db, ctx, month)
    f = first.figures
    assert figure(f, "usage.posts_published", "demo").value == "1"
    assert figure(f, "usage.posts_published", "live").value == "0"
    assert figure(f, "usage.emails_sent", "demo").value == "2"
    assert figure(f, "usage.whatsapp_messages_sent", "demo").value == "1"
    assert int(figure(f, "usage.observations_synced", "demo").value) > 0
    assert figure(f, "usage.observations_synced", "live").value == "0"
    # The owner (created with the organization), the changed member and the one removed in
    # the month (active until then); a member added without an audit event (as the test
    # helper does) is not a seat the ledger knows of.
    assert figure(f, "usage.active_seats").value == "3"
    decisions = figure(f, "usage.gateway_decisions")
    assert int(decisions.value) >= 3
    assert decisions.inputs["allow"]
    cost = figure(f, "usage.ai_cost", currency="USD")
    assert (cost.unit, cost.classification, cost.rows) == ("minor", "calculated", 1)
    assert int(cost.inputs["cost_nanos"]) > 0
    assert figure(f, "usage.media_cost", currency="USD").value == "0"
    assert first.ledgers["model_usage"].rows == 1

    # The month is still open.
    async with tenant_session(ctx, test_db.app_maker) as session:
        with pytest.raises(ProblemError, match="can be closed"):
            await usage.close_month(session, ctx, month, datetime.now(UTC))
    r = await client.post(
        f"/api/v1/orgs/{t.org}/usage/statements",
        json={"month": month.label},
        headers=auth(t.subs["owner"]),
    )
    assert problem(r) == (409, "month_open")

    # Closed once it has ended and settled (the clock moved on).
    later = month.end + usage.SETTLE
    async with tenant_session(ctx, test_db.app_maker) as session:
        closed = await usage.close_month(session, ctx, month, later)
    async with tenant_session(ctx, test_db.app_maker) as session:
        with pytest.raises(ProblemError, match="already closed"):
            await usage.close_month(session, ctx, month, later)
        audited = await session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "usage.statement.closed", AuditEvent.entity_id == closed.id
            )
        )
    assert audited is not None
    assert audited.data["inputs_sha256"] == closed.inputs_sha256
    assert audited.data["rows"]["model_usage"] == 1

    # P9 exit 3: recomputing the closed month from the ledgers gives the stored statement.
    again = await computed(test_db, ctx, month)
    assert again.inputs_sha256 == closed.inputs_sha256 == first.inputs_sha256
    assert again.figures_json() == closed.figures
    assert again.ledgers_json() == closed.ledgers
    stored = [MetricValue.model_validate(x) for x in closed.figures]
    assert stored == again.figures

    shown = await client.get(
        f"/api/v1/orgs/{t.org}/usage", params={"month": month.label}, headers=auth(t.subs["owner"])
    )
    assert shown.status_code == 200, shown.text
    body = shown.json()
    assert (body["meter"], body["open"], body["matches_statement"]) == (
        "usage_meter@1",
        True,
        True,
    )
    assert body["statement"]["inputs_sha256"] == closed.inputs_sha256
    assert body["figures"] == body["statement"]["figures"]

    # A ledger row added to the month afterwards shows: the statement no longer matches.
    org = Org(t.subs["owner"], UUID(t.org), UUID(t.brand), owner_id)
    await an_unattributed_call(test_db, org)
    body = (
        await client.get(
            f"/api/v1/orgs/{t.org}/usage",
            params={"month": month.label},
            headers=auth(t.subs["owner"]),
        )
    ).json()
    assert body["matches_statement"] is False
    assert body["ledgers"]["model_usage"]["rows"] == 2
    assert body["statement"]["ledgers"]["model_usage"]["rows"] == 1


def months_ago(n: int) -> usage.Month:
    first = datetime.now(UTC).date().replace(day=1)
    for _ in range(n):
        first = (first - timedelta(days=1)).replace(day=1)
    return usage.Month(first)


async def test_only_owners_close_ended_months_once_and_members_of_every_brand_read(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await make_org(client)
    base = f"/api/v1/orgs/{org.org_id}"
    admin, _ = await add_member(test_db, org.org_id, org.owner_id, "admin")
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    limited, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer", [org.brand_id])
    past = months_ago(2).label

    r = await client.get(f"{base}/usage", headers=auth(viewer))
    assert r.status_code == 200, r.text
    now = usage.Month.of(datetime.now(UTC))
    assert (r.json()["month"], r.json()["open"], r.json()["statement"]) == (now.label, True, None)
    assert problem(await client.get(f"{base}/usage", headers=auth(limited))) == (
        403,
        "all_brands_needed",
    )
    future = usage.Month(now.end.date()).label
    r = await client.get(f"{base}/usage", params={"month": future}, headers=auth(viewer))
    assert problem(r) == (422, "month_in_future")
    r = await client.get(f"{base}/usage", params={"month": "2026-13"}, headers=auth(viewer))
    assert r.status_code == 422

    close = {"month": past}
    assert (
        problem(await client.post(f"{base}/usage/statements", json=close, headers=auth(admin)))[0]
        == 403
    )
    r = await client.post(f"{base}/usage/statements", json=close, headers=auth(org.owner))
    assert r.status_code == 201, r.text
    made = r.json()
    # A month with nothing in it: real zeros (the ledgers have no rows), never missing.
    assert figure(made["figures"], "usage.posts_published", "live")["value"] == "0"
    assert figure(made["figures"], "usage.ai_cost", currency="USD")["status"] == "ok"
    assert {name: v["rows"] for name, v in made["ledgers"].items()}["model_usage"] == 0
    r = await client.post(f"{base}/usage/statements", json=close, headers=auth(org.owner))
    assert problem(r) == (409, "already_closed")
    listed = (await client.get(f"{base}/usage/statements", headers=auth(viewer))).json()
    assert [s["month"] for s in listed] == [past]
    shown = (await client.get(f"{base}/usage", params={"month": past}, headers=auth(viewer))).json()
    assert (shown["open"], shown["matches_statement"]) == (False, True)


async def test_usage_and_statements_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    a, b = await make_org(client), await make_org(client)
    await an_unattributed_call(test_db, a)
    past = months_ago(3)
    r = await client.post(
        f"{a.base}/usage/statements", json={"month": past.label}, headers=auth(a.owner)
    )
    assert r.status_code == 201, r.text

    # B's owner cannot read or close A's usage.
    assert (await client.get(f"{a.base}/usage", headers=auth(b.owner))).status_code in (403, 404)
    assert (await client.get(f"{a.base}/usage/statements", headers=auth(b.owner))).status_code in (
        403,
        404,
    )
    r = await client.post(
        f"{a.base}/usage/statements", json={"month": months_ago(4).label}, headers=auth(b.owner)
    )
    assert r.status_code in (403, 404)
    # B's own usage counts none of A's rows, and B sees none of A's statements.
    month = usage.Month.of(datetime.now(UTC))
    mine = (await client.get(f"{b.base}/usage", headers=auth(b.owner))).json()
    assert figure(mine["figures"], "usage.ai_cost", currency="USD")["rows"] == 0
    assert mine["ledgers"]["model_usage"]["rows"] == 0
    theirs = await computed(test_db, a.ctx(), month)
    assert theirs.ledgers["model_usage"].rows == 1
    assert (await client.get(f"{b.base}/usage/statements", headers=auth(b.owner))).json() == []
    # Even asked with A's id, B's tenant session sees no statement of A's (RLS).
    async with tenant_session(b.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(UsageStatement).where(UsageStatement.organization_id == a.org_id)
        )
        assert list(rows) == []
        leaked = await usage.compute(session, OrgContext(a.org_id, "system", None), month)
        assert leaked.ledgers["model_usage"].rows == 0


def test_months_are_utc_calendar_months() -> None:
    m = usage.Month.parse("2026-12")
    assert (m.start, m.end) == (
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert usage.Month.of(datetime(2027, 1, 31, 23, 59, tzinfo=UTC)).label == "2027-01"
    assert not usage.closable(m, datetime(2027, 1, 1, 0, 30, tzinfo=UTC))
    assert usage.closable(m, datetime(2027, 1, 1, 1, 0, tzinfo=UTC))
    with pytest.raises(ProblemError, match="YYYY-MM"):
        usage.Month.parse("12-2026")
