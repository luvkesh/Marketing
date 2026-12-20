"""Sends a brand's queued email campaigns on its simulated provider, as the EmailCampaign
workflow would, for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing is sent there. This runs the campaign's
batches (``mos.email.sending.attempt``: consent and suppression read again, the Action
Gateway's execution per batch, the connector worker's send) in this process until each
queued campaign is settled. The twin's messages live in this process's memory only, so it
then reads the provider's events for them through the real sync path, as the scheduled
account sync would (``integrations.sync`` stores the payload and its daily counts,
``email.events.ingest`` keeps the events). The campaign, its messages and its numbers say
what happened, which is what the Studio reads. It prints, per campaign, its status and
the unsubscribe page of its first message sent (by address), signed as in the email. A
campaign whose set send time is still ahead is left waiting, as the workflow would. Test
data only; not part of the product.

With ``--tests`` it sends the brand's queued test sends instead (``mos.email.proofs``), as
the EmailTestSend workflow would, and prints each one's status.

    uv run python -m tests.e2e_send_email <org id> <brand id> [--tests]
"""

import asyncio
import json
import sys
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.connectors.sdk import SyncWindow
from mos.connectors.simulated.email import EVENTS
from mos.contacts.models import Contact
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.email import events, proofs, sending, unsubscribe
from mos.email.models import TEST_OPEN, CampaignMessage, EmailCampaign, TestSend
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig

ROUNDS = 50


async def send(org_id: UUID, brand_id: UUID) -> dict[str, dict[str, str | None]]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    mail = unsubscribe.MailConfig(settings.unsubscribe_base, settings.unsubscribe_token_key)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        queued = list(
            await session.scalars(
                select(EmailCampaign.id)
                .where(
                    EmailCampaign.brand_id == brand_id,
                    EmailCampaign.status.in_(("queued", "sending")),
                    (EmailCampaign.send_at.is_(None))
                    | (EmailCampaign.send_at <= datetime.now(UTC)),
                )
                .order_by(EmailCampaign.created_at)
            )
        )
    out: dict[str, dict[str, str | None]] = {}
    for campaign_id in queued:
        status = "queued"
        for _ in range(ROUNDS):
            done = await sending.attempt(maker, ctx, store, tokens, mail, campaign_id)
            status = done.status
            if done.final or status not in ("queued", "sending"):
                break
        async with tenant_session(ctx, maker) as session:
            row = await session.get(EmailCampaign, campaign_id)
            account = (
                await session.get(IntegrationAccount, row.integration_account_id) if row else None
            )
            if account is None:
                raise SystemExit("the campaign's account is gone")
            today = datetime.now(UTC).date()
            outcome = await integrations.sync(
                session, ctx, store, account, resource=EVENTS, window=SyncWindow(today, today)
            )
            if outcome.problem is not None:
                raise SystemExit(f"sync failed: {outcome.problem}")
            await events.ingest(session, ctx, account, outcome.email_events)
        async with tenant_session(ctx, maker) as session:
            first = await session.scalar(
                select(CampaignMessage.id)
                .join(Contact, Contact.id == CampaignMessage.contact_id)
                .where(CampaignMessage.campaign_id == campaign_id, CampaignMessage.status == "sent")
                .order_by(Contact.email)
                .limit(1)
            )
        page = None
        if first is not None:
            link = unsubscribe.links(mail, org_id, first).page
            page = "/unsubscribe/" + link.rsplit("/", 1)[1]
        out[str(campaign_id)] = {"status": status, "unsubscribe": page}
    return out


async def send_tests(org_id: UUID, brand_id: UUID) -> dict[str, str]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    mail = unsubscribe.MailConfig(settings.unsubscribe_base, settings.unsubscribe_token_key)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        queued = list(
            await session.scalars(
                select(TestSend.id)
                .where(TestSend.brand_id == brand_id, TestSend.status.in_(TEST_OPEN))
                .order_by(TestSend.created_at)
            )
        )
    out: dict[str, str] = {}
    for test_id in queued:
        done = await proofs.attempt(maker, ctx, store, tokens, mail, test_id)
        out[str(test_id)] = done.status
    return out


if __name__ == "__main__":
    org, brand = sys.argv[1:3]
    if "--tests" in sys.argv[3:]:
        found: object = asyncio.run(send_tests(UUID(org), UUID(brand)))
    else:
        found = asyncio.run(send(UUID(org), UUID(brand)))
    sys.stdout.write(json.dumps(found) + "\n")
