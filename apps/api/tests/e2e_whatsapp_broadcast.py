"""Sample contacts who agreed to WhatsApp messages and an INR budget (``seed``), or a brand's
queued WhatsApp broadcasts sent on its simulated account and Meta's statuses read back
(``send``), for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing is sent there. ``seed`` adds, as the
organization's owner, demo contacts with a recorded WhatsApp opt-in (numbers the twin
reports on by their last digits: delivered, read, not delivered, only sent) and a total INR
budget, and prints how many. ``send`` runs each queued broadcast's batches
(``broadcasting.attempt``: the Action Gateway's execution, the connector worker's send)
until it stops, then reads each account's ``messages`` through the real sync path
(``integrations.sync``, ``statuses.ingest``, which settles each broadcast's reservation to
what was charged) and prints, per broadcast, its status. The twin keeps its templates and
messages in this process's memory, so ``send`` first gives it the brand's approved
templates, as Meta holds them. Test data only; not part of the product.

    uv run python -m tests.e2e_whatsapp_broadcast seed|send <org id> <brand id>
"""

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.budget import service as budgets
from mos.connectors.sdk import SyncWindow
from mos.connectors.simulated.whatsapp import MESSAGES, SimulatedWhatsApp, _Template
from mos.contacts import service as contacts
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.whatsapp import broadcasting, costs, statuses
from mos.whatsapp.models import BROADCAST_IN_FLIGHT, WhatsAppBroadcast, WhatsAppTemplate

ROUNDS = 20
# Delivered, delivered then read, read at once, not delivered (131049), only sent so far.
NUMBERS = ("+919876500011", "+919876500018", "+919876500019", "+919876511111", "+919876503333")


async def owner_of(org_id: UUID) -> OrgContext:
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, get_sessionmaker()) as session:
        owner = await session.scalar(
            select(Membership.user_id).where(Membership.role == "owner").limit(1)
        )
    if owner is None:
        raise SystemExit("no owner in that organization")
    return OrgContext(
        org_id=org_id,
        actor_type="user",
        actor_id=owner,
        user_id=owner,
        role="owner",
        permissions=permissions_for("owner"),
    )


async def seed(org_id: UUID, brand_id: UUID) -> dict[str, int]:
    ctx = await owner_of(org_id)
    today = datetime.now(UTC).date()
    async with tenant_session(ctx, get_sessionmaker()) as session:
        for n, phone in enumerate(NUMBERS, start=1):
            consent = contacts.ConsentIn(
                channel="whatsapp",
                status="opted_in",
                method="form",
                evidence="WhatsApp box on the fares page",
                notice_version="2026-12",
            )
            await contacts.add(
                session,
                ctx,
                brand_id,
                contacts.ContactIn(phone=phone, name=f"Sample {n}", consent=(consent,)),
                realm="demo",
            )
        await budgets.create(
            session,
            ctx,
            budgets.BudgetIn(
                name="Messaging",
                period="total",
                starts_on=today,
                ends_on=today + timedelta(days=90),
                limit_minor=100_000,
                currency="INR",
                time_zone="Asia/Kolkata",
                brand_id=brand_id,
            ),
        )
    return {"contacts": len(NUMBERS), "budgets": 1}


async def send(org_id: UUID, brand_id: UUID) -> dict[str, str]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        accounts = list(
            await session.scalars(
                select(IntegrationAccount)
                .where(
                    IntegrationAccount.brand_id == brand_id,
                    IntegrationAccount.platform == "simulated_whatsapp",
                    IntegrationAccount.status == "connected",
                )
                .order_by(IntegrationAccount.id)
            )
        )
        approved = list(
            await session.scalars(
                select(WhatsAppTemplate)
                .where(WhatsAppTemplate.brand_id == brand_id, WhatsAppTemplate.status == "approved")
                .order_by(WhatsAppTemplate.created_at)
            )
        )
        queued = list(
            await session.scalars(
                select(WhatsAppBroadcast.id)
                .where(
                    WhatsAppBroadcast.brand_id == brand_id,
                    WhatsAppBroadcast.status.in_(BROADCAST_IN_FLIGHT),
                )
                .order_by(WhatsAppBroadcast.created_at)
            )
        )
    twin = cast("SimulatedWhatsApp", integrations.connector_for("simulated_whatsapp"))
    refs = {a.id: a.account_ref for a in accounts}
    for t in approved:
        if t.integration_account_id not in refs:
            continue
        business = twin._business(refs[t.integration_account_id])
        if not any(m.name == t.name and m.language == t.language for m in business.templates):
            business.templates.append(
                _Template(
                    t.platform_ref or str(t.id),
                    t.name,
                    t.language,
                    t.category,
                    list(t.components),
                    status="APPROVED",
                )
            )
    for broadcast_id in queued:
        for _ in range(ROUNDS):
            done = await broadcasting.attempt(maker, ctx, store, tokens, broadcast_id)
            if done.final:
                break
    today = datetime.now(UTC).date()
    async with tenant_session(ctx, maker) as session:
        for account in accounts:
            outcome = await integrations.sync(
                session,
                ctx,
                store,
                account,
                resource=MESSAGES,
                window=SyncWindow(today - timedelta(days=1), today + timedelta(days=1)),
            )
            if outcome.problem is not None:
                raise SystemExit(f"sync failed: {outcome.problem}")
            await statuses.ingest(session, ctx, account, outcome.whatsapp_statuses)
            await costs.sweep(session, ctx, account.id)
        rows = await session.scalars(
            select(WhatsAppBroadcast)
            .where(WhatsAppBroadcast.brand_id == brand_id)
            .order_by(WhatsAppBroadcast.created_at)
        )
        return {r.name: r.status for r in rows}


if __name__ == "__main__":
    mode, org, brand = sys.argv[1:4]
    run = seed if mode == "seed" else send
    sys.stdout.write(json.dumps(asyncio.run(run(UUID(org), UUID(brand)))) + "\n")
