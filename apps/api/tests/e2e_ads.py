"""Runs paid campaigns' launches and decisions on the simulated ad platforms, as the
AdCampaign and AdDecision workflows would, for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing launches there. ``launch <campaign id>``
runs the engine (``mos.ads.launch.attempt``: the Action Gateway's redeemed request, the
connector worker, the read back) until the launch ends. The twin's campaigns live in each
process's memory only, so every later command starts by replaying, on its own twin, the
actions the platform already ran for the campaign (its ids are counted per account, so the
campaign keeps its id). ``decide <campaign id>`` then runs the engine of each of its
decisions that is still running;
``spend <campaign id> <days> [<extra minor>]`` moves the twin's clock to noon ``days``
after the first day, has the platform report ``extra minor`` more than it spent on the
campaign's second day, reads the account's spend as a sync would, checks the days read and
weighs the hard budgets over it as the SpendCheck workflow would, and pauses the campaigns
under a budget the spend reached as BudgetStop would. ``learned <campaign id>`` ends the
campaign's learning period a minute ago, as if its first days had passed, so the decisions
offered after it (a budget, the creative, who sees it) can be made. Test data only; not
part of the product.

    uv run python -m tests.e2e_ads launch <org id> <campaign id>
    uv run python -m tests.e2e_ads learned <org id> <campaign id>
    uv run python -m tests.e2e_ads decide <org id> <campaign id>
    uv run python -m tests.e2e_ads spend <org id> <campaign id> <days> [<extra minor>]
"""

import asyncio
import json
import sys
from datetime import UTC, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.ads import budget_stops, campaigns, decisions, launch, spend_checks
from mos.ads import leads as ad_leads
from mos.ads.models import AdCampaign, AdDecision
from mos.connectors import ads as ad_rules
from mos.connectors import registry
from mos.connectors.sdk import ApprovedAction, SyncWindow
from mos.connectors.simulated import shared as twin_state
from mos.connectors.simulated.ads import TIME_ZONE, _SimulatedAds
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionExecution, ActionRequest
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.leads import api as lead_signals

ATTEMPTS = 6


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def _deps() -> tuple[S3ObjectStore, TokenConfig]:
    settings = get_settings()
    store = S3ObjectStore.from_settings(settings)
    return store, TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)


async def _replay(org_id: UUID, campaign_id: UUID) -> tuple[AdCampaign, IntegrationAccount]:
    """What the platform holds: every action it ran for the campaign, in order."""
    async with tenant_session(_system(org_id), get_sessionmaker()) as session:
        c = await session.get(AdCampaign, campaign_id)
        assert c is not None
        account = await session.get(IntegrationAccount, c.integration_account_id)
        assert account is not None
        ids = list(
            await session.scalars(select(AdDecision.id).where(AdDecision.ad_campaign_id == c.id))
        )
        keys = [ActionRequest.idempotency_key.startswith(f"ad-campaign:{c.id}:")] + [
            ActionRequest.idempotency_key.startswith(f"ad-decision:{i}:") for i in ids
        ]
        ran = (
            await session.execute(
                select(ActionRequest)
                .join(ActionExecution, ActionExecution.action_request_id == ActionRequest.id)
                .where(ActionExecution.status == "succeeded", or_(*keys))
                .order_by(ActionExecution.started_at)
            )
        ).scalars()
        actions = [
            ApprovedAction(r.id, r.action_type, dict(r.payload), r.payload_hash, r.idempotency_key)
            for r in ran
        ]
    twin = registry.get(account.platform)
    assert isinstance(twin, _SimulatedAds)
    # With shared twin state (the default) the platform already holds what other processes
    # ran; replaying it would make each campaign twice. Only a twin of this process alone
    # needs the replay.
    if not twin_state.enabled():
        for action in actions:
            await twin.execute(integrations.account_for(account), action)
    return c, account


async def launched(org_id: UUID, campaign_id: UUID) -> str:
    store, tokens = _deps()
    done = launch.LaunchAttempt("missing")
    for _ in range(ATTEMPTS):
        async with tenant_session(_system(org_id), get_sessionmaker()) as session:
            done = await launch.attempt(session, _system(org_id), store, tokens, campaign_id)
        if done.final or done.status == "awaiting_approval":
            break
    return done.status


async def decided(org_id: UUID, campaign_id: UUID) -> list[str]:
    async with tenant_session(_system(org_id), get_sessionmaker()) as session:
        running = list(
            await session.scalars(
                select(AdDecision.id)
                .where(AdDecision.ad_campaign_id == campaign_id, AdDecision.status == "requested")
                .order_by(AdDecision.created_at)
            )
        )
    await _replay(org_id, campaign_id)
    store, tokens = _deps()
    out: list[str] = []
    for decision_id in running:
        done = decisions.DecisionAttempt("missing")
        for _ in range(ATTEMPTS):
            async with tenant_session(_system(org_id), get_sessionmaker()) as session:
                done = await decisions.attempt(session, _system(org_id), store, tokens, decision_id)
            if done.final or done.status == "awaiting_approval":
                break
        out.append(done.status)
    return out


async def learned(org_id: UUID, campaign_id: UUID) -> str:
    async with tenant_session(_system(org_id), get_sessionmaker()) as session:
        c = await session.get(AdCampaign, campaign_id)
        assert c is not None
        assert c.learning_until is not None
        c.learning_until = datetime.now(UTC) - timedelta(minutes=1)
        return c.learning_until.isoformat()


async def spent(org_id: UUID, campaign_id: UUID, days: int, extra_minor: int = 0) -> int:
    c, account = await _replay(org_id, campaign_id)
    twin = registry.get(account.platform)
    assert isinstance(twin, _SimulatedAds)
    if extra_minor and c.platform_ref:
        twin.discrepancy(
            account.account_ref, c.platform_ref, c.first_day + timedelta(days=1), extra_minor
        )
    day = c.first_day + timedelta(days=days)
    noon = datetime.combine(day, time(12), ZoneInfo(TIME_ZONE)).astimezone(UTC)
    twin.clock = lambda: noon
    store, _ = _deps()
    async with tenant_session(_system(org_id), get_sessionmaker()) as session:
        row = await session.get(IntegrationAccount, account.id)
        assert row is not None
        result = await integrations.sync(
            session,
            _system(org_id),
            store,
            row,
            resource="campaign_spend",
            window=SyncWindow(c.first_day, day - timedelta(days=1)),
        )
        if result.problem is not None:
            raise result.problem
        await spend_checks.check(session, _system(org_id), account.id, now=noon)
        _, tokens = _deps()
        for stop in await budget_stops.check(session, _system(org_id), account.id, now=noon):
            for _ in range(ATTEMPTS):
                done = await budget_stops.run(session, _system(org_id), store, tokens, stop.id)
                if done.final:
                    break
        return len(await campaigns.spend(session, c))


async def leads(org_id: UUID, campaign_id: UUID, days: int) -> int:
    """The form ad's leads read from its first day to ``days`` later, with the platform's
    clock moved ahead, kept as the scheduled sync keeps them; how many the campaign has."""
    c, account = await _replay(org_id, campaign_id)
    twin = registry.get(account.platform)
    assert isinstance(twin, _SimulatedAds)
    day = c.first_day + timedelta(days=days)
    noon = datetime.combine(day, time(12), ZoneInfo(TIME_ZONE)).astimezone(UTC)
    twin.clock = lambda: noon
    store, _ = _deps()
    async with tenant_session(_system(org_id), get_sessionmaker()) as session:
        row = await session.get(IntegrationAccount, account.id)
        assert row is not None
        result = await integrations.sync(
            session,
            _system(org_id),
            store,
            row,
            resource=ad_rules.LEADS,
            window=SyncWindow(c.first_day, day),
        )
        if result.problem is not None:
            raise result.problem
        kept = await ad_leads.keep_form_leads(session, _system(org_id), row, result.ad_leads)
        await ad_leads.hand_over(session, _system(org_id), kept, lead_signals.note_contact_signal)
        return len((await ad_leads.of_campaign(session, c)).shown)


if __name__ == "__main__":
    command, org, target = sys.argv[1:4]
    out: object
    if command == "launch":
        out = asyncio.run(launched(UUID(org), UUID(target)))
    elif command == "decide":
        out = asyncio.run(decided(UUID(org), UUID(target)))
    elif command == "learned":
        out = asyncio.run(learned(UUID(org), UUID(target)))
    elif command == "leads":
        out = asyncio.run(leads(UUID(org), UUID(target), int(sys.argv[4])))
    else:
        extra = int(sys.argv[5]) if len(sys.argv) > 5 else 0
        out = asyncio.run(spent(UUID(org), UUID(target), int(sys.argv[4]), extra))
    sys.stdout.write(json.dumps(out) + "\n")
