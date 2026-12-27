"""The Phase 6 exit criteria (DEVELOPMENT_ROADMAP.md, backlog 6.7.1), on the simulated CMS,
Search Console, Analytics, Web Vitals and email twins, end to end through the outbox relay,
Temporal and the connector worker:

1. a WordPress change and a Shopify change go draft, preview, checks (staged), approval,
   publish, verification and rollback, every step audited;
2. protected zones cannot be modified: refused when drafted, when a zone added later covers
   a draft or an approved change, when it covers a change already on its way, and by the CMS
   itself;
3. a site's SEO numbers come only from Search Console and Google Analytics, and its Core Web
   Vitals only from the Chrome UX Report and PageSpeed Insights;
4. email: an unsubscribe is honoured by the next batch, and nobody without consent is sent
   an email.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.connectors import registry as connectors
from mos.connectors.sdk import Account, PermanentError
from mos.connectors.simulated.website import SimulatedSite
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.email import sending
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.pages import PAGE_KPIS
from mos.measurement.registry import registry as kpis
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import ChangeReport, EmailCampaignRequest, SiteChangeRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import EmailCampaignWorkflow, SiteChangeWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests.conftest import DbHandles
from tests.connector_conformance import approved as approved_action
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_email_campaigns import MAIL, ask, campaign, contact, email_adaptation, recipients
from tests.test_email_campaigns import shown as campaign_shown
from tests.test_email_campaigns import twin as mail_twin
from tests.test_email_events import page as unsubscribe_token
from tests.test_outbox_relay import drain
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS
from tests.test_site_changes import META, act, draft, drafted, page_at
from tests.test_site_publishing import ask as publish_key
from tests.test_site_publishing import requests_for, send, shown

# Where a site's numbers may come from (P6 exit 3).
SEARCH_AND_ANALYTICS = {"search_console", "ga4", "simulated_search_console", "simulated_analytics"}
CRUX_AND_PSI = {"simulated_web_vitals"}
NEW_TITLE = "About our team"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


def cms(platform: str) -> SimulatedSite:
    return cast("SimulatedSite", connectors.get(platform))


async def cms_site(t: Team, platform: str, ref: str) -> dict[str, Any]:
    account = await connect(t, platform, ref)
    body = {"name": f"{platform} site", "integration_account_id": account["id"]}
    return await t.made("owner", "POST", "/sites", body)


async def zone(t: Team, site: dict[str, Any], pattern: str) -> None:
    body = {"kind": "path", "pattern": pattern, "reason": "Legal reviews this page."}
    made = await t.client.post(
        f"{t.base}/sites/{site['id']}/zones", json=body, headers=auth(t.subs["owner"], mfa=True)
    )
    assert made.status_code == 201, made.text


async def ready(t: Team, site: dict[str, Any], path: str) -> dict[str, Any]:
    """An approved change of one page's title, its checks passed."""
    page = await page_at(t, site, path)
    change = await drafted(t, site, page_ref=page["ref"], fields={"title": NEW_TITLE})
    assert (await act(t, site, "marketer", change, "submit")).status_code == 200
    decided = await act(t, site, "approver", change, "decision", {"decision": "approved"})
    assert decided.status_code == 200, decided.text
    out: dict[str, Any] = decided.json()
    return out


async def audited(t: Team, test_db: DbHandles, change_id: str) -> list[str]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id == UUID(change_id))
            .order_by(AuditEvent.seq)
        )
        return list(rows)


async def finished(temporal_client: Client, t: Team, change_id: str) -> ChangeReport:
    request = SiteChangeRequest(org_id=UUID(t.org), change_id=UUID(change_id))
    handle = temporal_client.get_workflow_handle_for(SiteChangeWorkflow.run, request.workflow_id)
    report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=90)
    return report


async def public_title(t: Team, platform: str, ref: str, path: str) -> str:
    # The team's own practice account: the twin keeps each organization's and brand's apart.
    account = Account(UUID(t.org), UUID(t.brand), ref, "demo")
    page = await cms(platform).fetch_public(account, path)
    assert page.status_code == 200
    return page.body


def site_inputs() -> tuple[set[str], set[str]]:
    """The metrics a page's numbers and a site's Core Web Vitals are made of."""
    pages: set[str] = set()
    for key in PAGE_KPIS:
        kpi = kpis().get(key)
        assert kpi is not None, key
        pages |= set(kpi.inputs)
    vitals = {name for k in kpis().latest() if k.category == "site_health" for name in k.inputs}
    return pages, vitals


@pytest.mark.temporal
async def test_p6_exit_site_changes_are_published_verified_and_rolled_back_and_zones_hold(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    run = uuid4().hex[:8]
    refs = {"simulated_wordpress": f"wp-{run}", "simulated_shopify": f"shop-{run}"}
    sites = {p: await cms_site(t, p, ref) for p, ref in refs.items()}
    about = {"simulated_wordpress": "/about", "simulated_shopify": "/pages/about-us"}
    other = {"simulated_wordpress": "/flights-to-goa", "simulated_shopify": "/pages/flights-to-goa"}

    # (1) Draft, preview, checks, approval: nothing reaches the site or the gateway yet.
    changes: dict[str, dict[str, Any]] = {}
    for platform, site in sites.items():
        page = await page_at(t, site, about[platform])
        change = await drafted(
            t, site, page_ref=page["ref"], fields={"title": NEW_TITLE, "meta_description": META}
        )
        # The preview: the page as it is now beside what it would become.
        preview = await shown(t, site, change["id"])
        assert preview["before"]["fields"]["title"] == "About us"
        assert preview["fields"]["title"] == NEW_TITLE
        assert preview["before"]["version"] == page["version"]
        submitted = (await act(t, site, "marketer", change, "submit")).json()
        assert (submitted["status"], submitted["qa"]["outcome"]) == ("in_review", "passed")
        decided = await act(t, site, "marketer", change, "decision", {"decision": "approved"})
        assert decided.status_code == 403
        yes = (await act(t, site, "approver", change, "decision", {"decision": "approved"})).json()
        assert yes["status"] == "approved"
        assert yes["decided_by"] != yes["created_by"]
        assert await requests_for(t, test_db, change["id"]) == []
        r = await act(t, site, "marketer", change, "publish", publish_key())
        assert r.status_code == 202, r.text
        changes[platform] = change

    # (2) Protected zones: the CMS's own and the defaults refuse a draft.
    wordpress, shopify = sites["simulated_wordpress"], sites["simulated_shopify"]
    for site, path in (
        (wordpress, "/cart"),
        (wordpress, "/checkout"),
        (wordpress, "/refund-policy"),
        (shopify, "/policies/refund-policy"),
    ):
        page = await page_at(t, site, path)
        refused = await draft(t, site, page_ref=page["ref"], fields={"title": "Changed"})
        assert problem(refused) == (409, "protected_zone"), path
    theme = await draft(t, shopify, page_kind="theme", slug="dark", fields={"title": "x"})
    assert problem(theme) == (409, "protected_zone")
    # A zone added later covers an approved change: it is refused before the gateway.
    approved_wp = await ready(t, wordpress, other["simulated_wordpress"])
    await zone(t, wordpress, other["simulated_wordpress"])
    late = await act(t, wordpress, "marketer", approved_wp, "publish", publish_key())
    assert problem(late) == (409, "protected_zone")
    # ...and one already on its way fails at its attempt, before the gateway.
    queued_shop = await ready(t, shopify, other["simulated_shopify"])
    on_its_way = await act(t, shopify, "marketer", queued_shop, "publish", publish_key())
    assert on_its_way.status_code == 202, on_its_way.text
    await zone(t, shopify, other["simulated_shopify"])
    # The CMS itself refuses a write to a protected page, whatever it is given.
    cart = await page_at(t, wordpress, "/cart")
    account = Account(UUID(t.org), UUID(t.brand), refs["simulated_wordpress"], "demo")
    write = approved_action(
        "website.content_update",
        f"site-{uuid4()}",
        ref=cart["ref"],
        base_version=cart["version"],
        fields={"title": "Changed"},
    )
    with pytest.raises(PermanentError):
        await cms("simulated_wordpress").execute(account, write)

    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    worker = build_worker(temporal_client, settings, "connectors", deps)
    rollbacks: dict[str, dict[str, Any]] = {}
    try:
        async with orchestration, worker:
            assert await relay_batch(relay_maker, relay.deliver) >= 3
            for change in changes.values():
                assert (await finished(temporal_client, t, change["id"])).status == "published"
            assert (await finished(temporal_client, t, queued_shop["id"])).status == "failed"
            # (1) Verified: the CMS's read and the public address show it.
            for platform, change in changes.items():
                live = await shown(t, sites[platform], change["id"])
                assert live["status"] == "published"
                assert live["verified_at"] is not None
                assert live["qa"]["stage"] == "pre_publish"
                body = await public_title(t, platform, refs[platform], about[platform])
                assert NEW_TITLE in body
                r = await act(t, sites[platform], "marketer", change, "rollback", publish_key())
                assert r.status_code == 202, r.text
                rollbacks[platform] = r.json()
            assert await relay_batch(relay_maker, relay.deliver) >= 2
            for rollback in rollbacks.values():
                assert (await finished(temporal_client, t, rollback["id"])).status == "published"
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()

    for platform, change in changes.items():
        site, ref = sites[platform], refs[platform]
        assert (await shown(t, site, change["id"]))["status"] == "rolled_back"
        body = await public_title(t, platform, ref, about[platform])
        assert NEW_TITLE not in body
        assert "About us" in body
        assert cms(platform).sent(ref, change["id"]) == 1
        assert cms(platform).sent(ref, rollbacks[platform]["id"]) == 1
        # Each send was its own gateway request, as the person who asked for it.
        (published,) = await requests_for(t, test_db, change["id"])
        (undone,) = await requests_for(t, test_db, rollbacks[platform]["id"])
        for asked in (published, undone):
            assert (asked.action_type, asked.decision) == ("website.content_update", "allow")
            assert asked.requester_type == "user"
        # Every step audited, in order.
        assert await audited(t, test_db, change["id"]) == [
            "website.change_drafted",
            "website.change_checks_passed",
            "website.change_submitted",
            "website.change_approved",
            "website.change.queued",
            "website.change_checks_passed",
            "website.change.published",
            "website.change.rolled_back",
        ]
        steps = await audited(t, test_db, rollbacks[platform]["id"])
        assert steps[0] == "website.change.queued"
        assert steps[-1] == "website.change.published"

    # (2) The protected changes never reached the gateway or the site.
    failed = await shown(t, shopify, queued_shop["id"])
    assert failed["reason"].startswith("A protected zone covers /pages/flights-to-goa now")
    assert await requests_for(t, test_db, queued_shop["id"]) == []
    assert await requests_for(t, test_db, approved_wp["id"]) == []
    assert cms("simulated_shopify").sent(refs["simulated_shopify"], queued_shop["id"]) == 0
    assert cms("simulated_wordpress").sent(refs["simulated_wordpress"], approved_wp["id"]) == 0


def test_p6_exit_seo_from_search_console_and_analytics_vitals_from_crux_and_psi() -> None:
    page_inputs, vitals_inputs = site_inputs()
    assert page_inputs
    assert vitals_inputs
    assert all(name.startswith(("field_", "lab_")) for name in vitals_inputs)
    reporting_pages, reporting_vitals = set(), set()
    for platform, connector in connectors.connectors().items():
        reported = set(connector.profile.metrics)
        if reported & page_inputs:
            assert connector.profile.page_numbers is not None, platform
            reporting_pages.add(platform)
        if reported & vitals_inputs:
            assert connector.profile.web_vitals is not None, platform
            reporting_vitals.add(platform)
    assert reporting_pages <= SEARCH_AND_ANALYTICS
    assert reporting_vitals <= CRUX_AND_PSI
    assert {"simulated_search_console", "simulated_analytics"} <= reporting_pages
    assert reporting_vitals == CRUX_AND_PSI


@pytest.mark.integration
async def test_p6_exit_a_sites_numbers_are_read_only_from_those_services(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await cms_site(t, "simulated_wordpress", f"wp-{uuid4().hex[:8]}")
    search = await connect(t, "simulated_search_console", site["domain"])
    traffic = await connect(t, "simulated_analytics", f"prop-{uuid4().hex[:8]}")
    social = await connect(t, "simulated_social", f"demo-{uuid4().hex[:6]}")
    path = f"/sites/{site['id']}/page-accounts"
    refused = await t.call("owner", "PUT", path, {"account_ids": [social["id"]]})
    assert problem(refused) == (422, "no_page_reads")
    linked = {"account_ids": [search["id"], traffic["id"]]}
    assert (await t.call("owner", "PUT", path, linked)).status_code == 200
    vitals_path = f"/sites/{site['id']}/vitals"
    wrong = await t.call("owner", "POST", vitals_path, {"platform": "simulated_email"})
    assert problem(wrong) == (422, "not_web_vitals")
    vitals = await t.made("owner", "POST", vitals_path, {"platform": "simulated_web_vitals"})

    # A change goes live, so its page is tracked; each service is read as its sync would.
    change = await ready(t, site, "/about")
    assert (await act(t, site, "marketer", change, "publish", publish_key())).status_code == 202
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    today = datetime.now(UTC).date()
    for account_id, resource, days in (
        (search["id"], "page_search", 7),
        (traffic["id"], "page_traffic", 7),
        (vitals["account"]["id"], "field_vitals", 1),
    ):
        body = {
            "resource": resource,
            "window_start": (today - timedelta(days=days)).isoformat(),
            "window_end": (today - timedelta(days=1)).isoformat(),
        }
        await t.made("owner", "POST", f"/integrations/{account_id}/sync", body)

    numbers = await t.made(
        "viewer", "GET", f"/sites/{site['id']}/changes/{change['id']}/numbers", None
    )
    assert {a["account_id"] for a in numbers["accounts"]} == {search["id"], traffic["id"]}
    read = await t.made("viewer", "GET", vitals_path, None)
    origin = read["addresses"][0]
    assert {v["classification"] for r in origin["field"] for v in r["values"]} <= {
        "measured",
        "unavailable",
    }
    # Every stored page and vitals number traces to one of those services' accounts.
    page_inputs, vitals_inputs = site_inputs()
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = list(
            await session.execute(
                select(MetricObservation.metric_key, DataSource.connector)
                .join(DataSource, DataSource.id == MetricObservation.data_source_id)
                .where(
                    MetricObservation.organization_id == UUID(t.org),
                    MetricObservation.metric_key.in_(page_inputs | vitals_inputs),
                )
            )
        )
        linked_accounts = list(
            await session.scalars(
                select(IntegrationAccount.platform).where(
                    IntegrationAccount.organization_id == UUID(t.org)
                )
            )
        )
    assert "simulated_social" in linked_accounts
    found = {(key in page_inputs, connector) for key, connector in rows}
    assert {c for is_page, c in found if is_page} == {
        "simulated_search_console",
        "simulated_analytics",
    }
    assert {c for is_page, c in found if not is_page} == CRUX_AND_PSI


@pytest.mark.temporal
async def test_p6_exit_email_honours_an_unsubscribe_by_the_next_batch_and_needs_consent(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await drain(relay_maker)
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    for name in ("asha", "ravi", "meera"):
        await contact(t, f"{name}@example.test")
    # Kiran gave no consent; Dev opted in and then out.
    await contact(t, "kiran@example.test", opted_in=False)
    dev = await contact(t, "dev@example.test")
    out = {
        "channel": "email",
        "status": "opted_out",
        "method": "manual",
        "evidence": "Asked us on the phone",
    }
    await t.made("marketer", "POST", f"/contacts/{dev['id']}/consent", out)
    adaptation = await email_adaptation(t, test_db)
    first = await campaign(t, adaptation, account)
    assert (await ask(t, first)).status_code == 202

    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(
        maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS, mail=MAIL
    )
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    worker = build_worker(temporal_client, settings, "connectors", deps)

    async def campaign_done(row: dict[str, Any]) -> ChangeReport:
        request = EmailCampaignRequest(org_id=UUID(t.org), campaign_id=UUID(row["id"]))
        handle = temporal_client.get_workflow_handle_for(
            EmailCampaignWorkflow.run, request.workflow_id
        )
        report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=90)
        return report

    try:
        async with orchestration, worker:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            assert (await campaign_done(first)).status == "sent"
            got = await recipients(t, first)
            # (4) Only the contacts with consent now were sent anything.
            assert {e for e, m in got.items() if m["status"] == "sent"} == {
                "asha@example.test",
                "ravi@example.test",
                "meera@example.test",
            }
            sent_to = {s.to for s in mail_twin().sent(ref)}
            assert "kiran@example.test" not in sent_to
            assert "dev@example.test" not in sent_to

            # A second campaign: one batch goes, then someone uses the first one's link.
            monkeypatch.setattr(sending, "MAX_BATCH", 1)
            second = await campaign(t, adaptation, account)
            assert (await ask(t, second)).status_code == 202
            done = await sending.attempt(
                test_db.app_maker, system(t), s3_store, TOKENS, MAIL, UUID(second["id"])
            )
            assert done.status == "sending"
            listed = await recipients(t, second)
            waiting = next(e for e, m in listed.items() if m["status"] == "pending")
            token = unsubscribe_token(t, got[waiting]["id"])
            r = await client.post(f"/api/v1/unsubscribe/{token}", json={"one_click": True})
            assert (r.status_code, r.json()["unsubscribed"]) == (200, True)
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            assert (await campaign_done(second)).status == "sent"
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()

    # (4) The next batch skipped the person who unsubscribed; they got only the first one.
    listed = await recipients(t, second)
    assert listed[waiting]["status"] == "skipped"
    assert listed[waiting]["skip_reason"] == sending.NOT_REACHABLE
    assert [s.to for s in mail_twin().sent(ref)].count(waiting) == 1
    assert "kiran@example.test" not in listed
    assert "dev@example.test" not in listed
    assert (await campaign_shown(t, second))["status"] == "sent"
