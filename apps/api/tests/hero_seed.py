"""Verified posts for hero content tests and browser tests (backlog 7.3): one approved
adaptation published by the real engine on many Simulated accounts of its channel (one
live publication per adaptation and account), each account's ``post_metrics`` read by a
real sync, until the brand has enough posts for a baseline and at least one has taken
off. Twin posts live in this process's memory, so the syncs run here. Test data only."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.connectors.sdk import SyncWindow
from mos.connectors.simulated.publishing import POST_METRICS
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import ObjectStore
from mos.creative.models import ChannelAdaptation
from mos.iam.permissions import permissions_for
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.publishing import engine, hero
from mos.publishing import service as publications
from mos.publishing.models import MAX_ATTEMPTS


def person(org_id: UUID, user_id: UUID, role: str = "owner") -> OrgContext:
    return OrgContext(
        org_id, "user", user_id, user_id=user_id, role=role, permissions=permissions_for(role)
    )


async def _post_once(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    tokens: integrations.TokenConfig,
    ctx: OrgContext,
    brand_id: UUID,
    adaptation: ChannelAdaptation,
    n: int,
) -> UUID:
    system = OrgContext(ctx.org_id, "system", None)
    ref = f"hero-{uuid4().hex[:10]}-{n}"
    async with tenant_session(ctx, maker) as session:
        made = await integrations.connect(
            session,
            ctx,
            store,
            tokens,
            brand_id,
            platform=f"simulated_{adaptation.channel}",
            account_ref=ref,
            display_name=f"Page {n}",
        )
        assert made.account is not None, made.problem
        account_id = made.account.id
        when = datetime.now(UTC) + timedelta(minutes=5)
        scheduled = await publications.schedule(
            session,
            ctx,
            brand_id,
            publications.ScheduleIn(adaptation.id, account_id, when, f"hero-seed-{uuid4()}"),
        )
        assert scheduled.publication is not None, scheduled.problem
        publication_id = scheduled.publication.id
    for _ in range(MAX_ATTEMPTS):
        async with tenant_session(system, maker) as session:
            done = await engine.attempt(
                session, system, store, tokens, publication_id, now=when + timedelta(minutes=1)
            )
        if done.final:
            break
    assert done.status == "published", done
    today = datetime.now(UTC).date()
    async with tenant_session(system, maker) as session:
        row = await session.get(IntegrationAccount, account_id)
        assert row is not None
        outcome = await integrations.sync(
            session, system, store, row, resource=POST_METRICS, window=SyncWindow(today, today)
        )
        assert outcome.problem is None, outcome.problem
    return publication_id


async def verified_posts(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    tokens: integrations.TokenConfig,
    org_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    adaptation_id: UUID,
    *,
    at_least: int = 21,
    most: int = 80,
) -> list[UUID]:
    """Publishes ``at_least`` verified posts, then more (up to ``most``) until hero
    scoring finds a candidate; returns the publications made."""
    ctx = person(org_id, user_id)
    async with tenant_session(ctx, maker) as session:
        adaptation = await session.scalar(
            select(ChannelAdaptation).where(ChannelAdaptation.id == adaptation_id)
        )
        assert adaptation is not None
    made: list[UUID] = []
    while len(made) < most:
        made.append(await _post_once(maker, store, tokens, ctx, brand_id, adaptation, len(made)))
        if len(made) < at_least:
            continue
        async with tenant_session(ctx, maker) as session:
            scored = await hero.refresh(session, ctx, brand_id, today=datetime.now(UTC).date())
        if any(s.candidate for s in scored):
            break
    return made
