"""Security round three (2026-12-24): secrets stay out of logs and answers, and practice
(simulated) platforms keep each organization's and brand's accounts apart, though the
Account ID is free text two businesses can both type."""

import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from mos.connectors.sdk import Account, PermanentError, SyncWindow
from mos.connectors.simulated.publishing import POST_METRICS, SimulatedPublisher
from mos.connectors.simulated.website import SimulatedSite
from mos.connectors.simulated.whatsapp import SimulatedWhatsApp
from mos.core.errors import install_handlers
from tests.connector_conformance import approved

MARKER = "SECRET-MARKER-7f3a9c"


# --- 1. Practice (simulated) platforms are shared by every organization ------------------
#
# One twin per platform serves every tenant (mos.connectors.registry; with
# simulated_shared_state its state is one Redis key per platform, ``mos:twin:<platform>``),
# and its rows are told apart by ``account_ref`` only, which the person types when
# connecting a practice account. Account.organization_id is never looked at.


def _account(ref: str) -> Account:
    return Account(uuid4(), uuid4(), ref, "demo")


async def test_practice_posts_of_org_a_are_not_synced_or_deleted_by_org_b() -> None:
    twin = SimulatedPublisher("facebook")
    a, b = _account("my-page"), _account("my-page")
    assert a.organization_id != b.organization_id
    sent = await twin.execute(
        a,
        approved(
            "content.publish",
            "k-a",
            publication_id=str(uuid4()),
            format="post",
            copy={"text": f"A's launch {MARKER}"},
        ),
    )
    assert sent.platform_ref is not None
    today = datetime.now(UTC).date()
    seen_by_b = await twin.sync(b, POST_METRICS, SyncWindow(today - timedelta(days=1), today))
    # Org B's measurement receives org A's post and its numbers.
    assert not [o for o in seen_by_b.observations if o.entity_id == sent.platform_ref], (
        "org B's sync of a practice account read org A's post"
    )


async def test_practice_post_of_org_a_cannot_be_deleted_by_org_b() -> None:
    twin = SimulatedPublisher("facebook")
    a, b = _account("my-page"), _account("my-page")
    sent = await twin.execute(
        a,
        approved(
            "content.publish",
            "k-a",
            publication_id=str(uuid4()),
            format="post",
            copy={"text": "A's launch"},
        ),
    )
    # Org B can't take org A's post down: on B's account it does not exist.
    with pytest.raises(PermanentError):
        await twin.execute(
            b,
            approved(
                "content.delete", "k-b", change_id=str(uuid4()), platform_ref=sent.platform_ref
            ),
        )


async def test_practice_website_pages_of_org_a_are_not_read_or_changed_by_org_b() -> None:
    twin = SimulatedSite("wordpress")
    a, b = _account("my-site"), _account("my-site")
    made = await twin.execute(
        a,
        approved(
            "website.publish_new_page",
            "k-a",
            change_id=str(uuid4()),
            kind="post",
            slug="launch",
            fields={"title": "Launch", "body": f"<p>{MARKER}</p>"},
        ),
    )
    assert made.platform_ref is not None
    pages_b = await twin.pages(b)
    assert not any(MARKER in json.dumps(dict(p.fields)) for p in pages_b), (
        "org B reads org A's practice page text"
    )
    page = await twin.read_page(b, made.platform_ref)
    assert page is None, "org B reads org A's practice page by ref"


async def test_practice_whatsapp_templates_of_org_a_are_not_listed_to_org_b() -> None:
    twin = SimulatedWhatsApp()
    a, b = _account("my-number"), _account("my-number")
    await twin.execute(
        a,
        approved(
            "whatsapp.template_submit",
            "k-a",
            name="launch_offer",
            language="en",
            category="MARKETING",
            components=[{"type": "BODY", "text": f"Offer {MARKER}"}],
        ),
    )
    templates_b = await twin.templates(b)
    assert not any(MARKER in json.dumps(t.__dict__, default=str) for t in templates_b), (
        "org B lists org A's practice WhatsApp template"
    )


# --- 2. A 500 logs the SQL's bound values ------------------------------------------------
#
# mos.core.errors.unhandled logs the exception with exc_info. SQLAlchemy's StatementError
# renders "[parameters: ...]" into its text unless the engine was made with
# hide_parameters=True, which no engine in mos does (mos.core.db.get_engine, main.py
# platform engine, worker/relay engines). mos.core.observability promises no request
# bodies or user emails in logs.


async def test_an_unhandled_database_error_does_not_log_the_bound_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _OrigError(Exception):
        sqlstate = "23503"  # foreign_key_violation: not a unique conflict -> 500 path

    app = FastAPI()
    install_handlers(app)

    @app.post("/boom")
    async def boom() -> None:
        raise IntegrityError(
            "INSERT INTO contact (email, phone) VALUES ($1, $2)",
            (f"{MARKER}@example.com", "+919999999999"),
            _OrigError("fk"),
        )

    caplog.set_level(logging.ERROR, logger="mos.errors")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/boom")
    assert r.status_code == 500
    assert MARKER not in r.text
    logged = "\n".join(
        logging.Formatter().format(rec) for rec in caplog.records if rec.name == "mos.errors"
    )
    assert MARKER not in logged, "the 500 handler logged the statement's bound values"


def test_the_api_engine_hides_bound_values_in_errors() -> None:
    from mos.core.db import get_engine

    engine = get_engine()
    assert engine.sync_engine.hide_parameters, (
        "mos.core.db.get_engine makes the engine without hide_parameters=True"
    )


# --- 3. Sweep: a connection's token and issued keys never come back --------------------


@pytest.fixture
async def sweep_client(test_db: Any, s3_store: Any) -> AsyncIterator[AsyncClient]:
    from mos.core.config import Settings
    from tests.helpers import make_client

    settings = Settings(
        environment="ci",
        events_stream_seconds=1,
        events_heartbeat_seconds=1,
        api_rate_limit_per_minute=0,
    )
    async for c in make_client(test_db, store=s3_store, settings=settings):
        yield c


@pytest.mark.integration
async def test_sweep_no_get_answer_log_audit_or_event_carries_a_secret(
    sweep_client: AsyncClient,
    test_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from sqlalchemy import text as sql

    from mos.connectors import registry
    from mos.connectors.discord import DiscordWebhookConnector
    from mos.connectors.discord.twin import WEBHOOK_TOKEN, WEBHOOK_URL, DiscordTwin
    from mos.core.db import OrgContext, tenant_session
    from tests.helpers import auth
    from tests.test_api_integrations import make_org
    from tests.test_blackbox_isolation import openapi, routes_of

    client = sweep_client
    twin = DiscordTwin()
    monkeypatch.setitem(registry.connectors(), "discord", DiscordWebhookConnector(twin.client()))
    caplog.set_level(logging.DEBUG)
    org = await make_org(client)
    base = f"{org.base}/brands/{org.brand_id}"
    r = await client.post(
        f"{base}/integrations/tokens",
        json={"platform": "discord", "fields": {"webhook": WEBHOOK_URL}},
        headers=auth(org.owner),
    )
    assert r.status_code == 201, r.text
    secrets = {WEBHOOK_TOKEN}
    r = await client.post(f"{base}/ingestion-keys", headers=auth(org.owner, mfa=True))
    assert r.status_code == 201, r.text
    secrets.add(r.json()["secret"])
    r = await client.post(f"{base}/payment-provider/secret", headers=auth(org.owner, mfa=True))
    if r.status_code == 201:
        secrets.add(r.json()["secret"])

    leaked: list[str] = []
    called = 0
    for route in routes_of(openapi()):
        if route.method != "GET" or set(route.params) - {"org_id", "brand_id"}:
            continue
        if "/events" in route.path or route.path.startswith("/admin"):
            continue
        path = route.path.replace("{org_id}", str(org.org_id)).replace(
            "{brand_id}", str(org.brand_id)
        )
        got = await client.get(path, headers=auth(org.owner))
        called += 1
        for s in secrets:
            if s in got.text:
                leaked.append(f"{route.key} answered {s[:6]}...")
    assert called > 50
    for rec in caplog.records:
        line = f"{rec.getMessage()} {rec.__dict__} {rec.exc_text or ''}"
        for s in secrets:
            if s in line:
                leaked.append(f"log {rec.name}:{rec.levelname} carries {s[:6]}...: {line[:300]}")
    ctx = OrgContext(org.org_id, "user", org.owner_id, user_id=org.owner_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        for table in ("audit_event", "outbox_event", "action_request", "integration_sign_in"):
            dump = await session.scalar(
                sql(f"SELECT coalesce(string_agg(t::text, ' '), '') FROM {table} t")  # noqa: S608
            )
            for s in secrets:
                if s in (dump or ""):
                    leaked.append(f"{table} stores {s[:6]}...")
    assert leaked == []


# --- 4. httpx logs every request URL at INFO, and some URLs carry the token ---------------
#
# httpx writes "HTTP Request: GET <full URL> ..." at INFO on the "httpx" logger. The API
# process sets the root logger to MOS_LOG_LEVEL (INFO by default, mos.core.observability
# .configure_logging) and does not quiet "httpx", so these lines reach stdout / CloudWatch.
# Meta calls put the user/page access token in the query (mos.connectors.oauth
# _meta_subject, _meta_long_lived, revoke; mos.connectors.meta_api.MetaGraph.get), Telegram
# puts the bot token in the path, Discord the webhook token.


def test_api_logging_does_not_let_httpx_request_lines_through() -> None:
    from mos.core.observability import configure_logging

    configure_logging("json", "INFO")
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO), (
        "httpx's per-request INFO line (full URL, query included) is emitted by the API"
    )


async def test_meta_sign_in_does_not_log_the_access_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import httpx
    from pydantic import SecretStr

    from mos.connectors import oauth
    from mos.core.observability import configure_logging

    configure_logging("json", "INFO")
    token = f"EAAB{MARKER}"

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "1234567890"})

    app = oauth.OAuthApp("client", SecretStr("client-secret"), "https://app.test/cb")
    caplog.set_level(logging.INFO)
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        assert await oauth._meta_subject(http, app, SecretStr(token)) == "1234567890"
    logged = "\n".join(rec.getMessage() for rec in caplog.records)
    assert token not in logged, f"the Meta access token is in the log: {logged[:200]}"
