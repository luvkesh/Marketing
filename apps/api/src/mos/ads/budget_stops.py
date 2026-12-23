"""A hard budget reached by spend stops its campaigns (backlog 7.5.2).

The Action Gateway reserves what a campaign may spend before it runs, so a hard budget is
never promised past its limit. But the platforms report what was spent, and that can go
past it: a platform that delivers more than it was told, a campaign made in the ad
account, a budget tightened after its campaigns were reserved. After every read of an ad
account's spend (the ``SpendCheck`` workflow), each active hard budget enclosing that
spend is weighed in its current window: once what the platforms reported there
(estimated and confirmed) reaches the limit, the budget is reached (``budget_stop``, once
per window and version of the budget; audited, and ``ads.budget_reached`` on the event
stream, with the budget's brand when it has one).

The relay then starts ``BudgetStop``, which asks the gateway, as the budget itself
(requester type ``budget``, safety actions only), for an ``ads.pause`` of every active
paid campaign under it that may still spend in the window (``mos.ads.pausing``: once per
stop and campaign, read back paused). Campaigns made in the ad account are the brand's
own: their spend counts, but they are not paused. While the window lasts and the budget
stays as it was reached (the same version, active and hard), a campaign under it cannot
be resumed (409 ``budget_reached``): the owner raises the budget first, and spend that
reaches the new limit stops them again.

A budget that changed before every campaign was asked pauses nothing more under that
stop; what was paused stays paused, since a resume is a decision. Any change is a new
version of the budget, so spend still past its limit reaches it again at the next read.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import pausing
from mos.ads.models import AdCampaign, BudgetStop
from mos.audit import service as audit
from mos.budget import usage
from mos.budget.models import Budget, BudgetReservation, SpendRecord
from mos.connectors.ratelimit import RateLimiter
from mos.core.db import OrgContext
from mos.core.money import format_minor
from mos.core.storage import ObjectStore
from mos.governance.gateway import Requester
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox

REACHED: Final = "ads.budget_reached"
SETTLED: Final = "ads.budget_stop.settled"
# A campaign's days are its ad account's; a budget's may be another time zone's.
SLACK: Final = timedelta(days=1)


# How a campaign this budget paused reads (``asker``); ``state`` finds it by this.
PAUSED_PREFIX: Final = "Paused: the hard budget "
SPENT_UNTIL: Final = " is spent until "


def _day(d: date) -> str:
    """31 Dec 2026: a day as people read it."""
    return f"{d.day} {d:%b %Y}"


def in_force(stop: BudgetStop, b: Budget) -> bool:
    """The budget is still as it was reached: the same version (any change to it is a new
    one, which its spend has to reach again), active and hard."""
    return b.version == stop.budget_version and b.status == "active" and b.hard


def under(b: Budget, c: AdCampaign) -> bool:
    """Whether the budget encloses the campaign's spend (its planning campaign's budget,
    only that campaign's)."""
    return (
        c.currency == b.currency
        and (b.brand_id is None or b.brand_id == c.brand_id)
        and (b.channel is None or b.channel == c.channel)
        and (b.campaign_id is None or b.campaign_id == c.campaign_id)
    )


def may_spend_in(c: AdCampaign, start: date, end: date) -> bool:
    """Whether the campaign's days may meet ``[start, end)`` (a day's slack either way)."""
    return c.first_day < end + SLACK and c.last_day >= start - SLACK


# Reached.


async def _enclosing(session: AsyncSession, account: IntegrationAccount) -> list[Budget]:
    currencies = list(
        await session.scalars(
            select(SpendRecord.currency)
            .where(SpendRecord.integration_account_id == account.id)
            .distinct()
        )
    )
    if not currencies:
        return []
    rows = await session.scalars(
        select(Budget)
        .where(
            Budget.status == "active",
            Budget.hard.is_(True),
            Budget.currency.in_(currencies),
            or_(Budget.brand_id.is_(None), Budget.brand_id == account.brand_id),
            or_(Budget.channel.is_(None), Budget.channel == account.channel),
        )
        .order_by(Budget.id)
    )
    return list(rows)


async def _counts_account(session: AsyncSession, b: Budget, account: IntegrationAccount) -> bool:
    """A planning campaign's budget counts only the campaigns it reserved: some of them on
    this account."""
    if b.campaign_id is None:
        return True
    refs = select(SpendRecord.campaign_ref).where(SpendRecord.integration_account_id == account.id)
    found = await session.scalar(
        select(BudgetReservation.id)
        .where(BudgetReservation.budget_id == b.id, BudgetReservation.campaign_ref.in_(refs))
        .limit(1)
    )
    return found is not None


async def _stop_of(session: AsyncSession, b: Budget, window_start: date) -> BudgetStop | None:
    found: BudgetStop | None = await session.scalar(
        select(BudgetStop).where(
            BudgetStop.budget_id == b.id,
            BudgetStop.window_start == window_start,
            BudgetStop.budget_version == b.version,
        )
    )
    return found


async def check(
    session: AsyncSession,
    ctx: OrgContext,
    integration_account_id: UUID,
    sync_run_id: UUID | None = None,
    now: datetime | None = None,
) -> list[BudgetStop]:
    """After a read of the account's spend: the hard budgets enclosing it that its
    platforms' spend reached now, each once per window and version (new ones only)."""
    now = now or datetime.now(UTC)
    account = await session.get(IntegrationAccount, integration_account_id)
    if account is None:
        return []
    budgets = [
        b for b in await _enclosing(session, account) if await _counts_account(session, b, account)
    ]
    current = await usage.current(session, budgets, now)
    reached = []
    for b in budgets:
        w = current[b.id]
        spent = 0 if w is None else w.estimated_minor + w.confirmed_minor
        if w is None or spent <= 0 or spent < b.limit_minor:
            continue
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"budget-stop:{b.id}:{w.window.start}:{b.version}"},
        )
        if await _stop_of(session, b, w.window.start) is not None:
            continue
        stop = BudgetStop(
            organization_id=ctx.org_id,
            budget_id=b.id,
            budget_version=b.version,
            window_start=w.window.start,
            window_end=w.window.end,
            currency=b.currency,
            limit_minor=b.limit_minor,
            spent_minor=spent,
            kind="estimated" if w.estimated_minor > 0 else "confirmed",
            data_realm=account.data_realm,
            integration_account_id=account.id,
            sync_run_id=sync_run_id,
            reached_at=now,
            paused=0,
            failed=0,
        )
        session.add(stop)
        await session.flush()
        body = {
            "budget_id": str(b.id),
            "name": b.name,
            "window_start": stop.window_start.isoformat(),
            "window_end": stop.window_end.isoformat(),
            "limit_minor": stop.limit_minor,
            "spent_minor": stop.spent_minor,
            "currency": stop.currency,
            "kind": stop.kind,
            "integration_account_id": str(account.id),
        }
        await audit.record(session, ctx, REACHED, "budget_stop", stop.id, body)
        await outbox.emit(session, ctx, REACHED, "budget_stop", stop.id, body, brand_id=b.brand_id)
        reached.append(stop)
    return reached


# Stopping its campaigns.


def asker(stop: BudgetStop, b: Budget) -> pausing.Asker:
    spent = format_minor(stop.spent_minor, stop.currency)
    limit = format_minor(stop.limit_minor, stop.currency)
    last = _day(stop.window_end - timedelta(days=1))
    return pausing.Asker(
        requester=Requester("budget", str(b.id)),
        prefix=f"budget-stop:{stop.id}",
        target={"budget_stop_id": str(stop.id), "budget_id": str(b.id)},
        scope="budget",
        paused_reason=(
            f"{PAUSED_PREFIX}{b.name}{SPENT_UNTIL}{last} ({spent} of {limit}). It stays "
            "paused until you resume it, once the budget is raised."
        ),
        failed_prefix=f"The hard budget {b.name} is spent but could not pause it: ",
    )


async def _under(session: AsyncSession, stop: BudgetStop, b: Budget) -> list[AdCampaign]:
    q = select(AdCampaign).where(
        AdCampaign.status == "active",
        AdCampaign.platform_ref.is_not(None),
        AdCampaign.currency == stop.currency,
    )
    if b.brand_id is not None:
        q = q.where(AdCampaign.brand_id == b.brand_id)
    if b.channel is not None:
        q = q.where(AdCampaign.channel == b.channel)
    if b.campaign_id is not None:
        q = q.where(AdCampaign.campaign_id == b.campaign_id)
    rows = await session.scalars(
        q.order_by(AdCampaign.created_at, AdCampaign.id).with_for_update(skip_locked=True)
    )
    return [c for c in rows if may_spend_in(c, stop.window_start, stop.window_end)]


async def run(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    stop_id: UUID,
    limiter: RateLimiter | None = None,
) -> pausing.PauseRound:
    """One round: ask to pause each active campaign under the reached budget not settled
    yet. Once none is left, the stop is settled (audited once)."""
    stop = await session.get(BudgetStop, stop_id, with_for_update=True)
    if stop is None:
        return pausing.PauseRound(0, 0, 0)
    b = await session.get(Budget, stop.budget_id)
    assert b is not None  # noqa: S101 (FK)
    if in_force(stop, b) and stop.settled_at is None:
        done = await pausing.stop(
            session, ctx, store, tokens, asker(stop, b), await _under(session, stop, b), limiter
        )
    else:
        done = pausing.PauseRound(0, stop.failed, 0)
    stop.paused += done.paused
    stop.failed = done.failed
    if done.final and stop.settled_at is None:
        stop.settled_at = datetime.now(UTC)
        await audit.record(
            session,
            ctx,
            SETTLED,
            "budget_stop",
            stop.id,
            {
                "budget_id": str(b.id),
                "paused": stop.paused,
                "failed": stop.failed,
                "in_force": in_force(stop, b),
            },
        )
    await session.flush()
    return done


# Read.


@dataclass(frozen=True)
class Holding:
    stop: BudgetStop
    budget: Budget


async def holding(
    session: AsyncSession, c: AdCampaign, now: datetime | None = None
) -> Holding | None:
    """A reached hard budget that keeps the campaign paused now: in force, its window
    today's and the campaign's days in it."""
    now = now or datetime.now(UTC)
    rows = await session.execute(
        select(BudgetStop, Budget)
        .join(Budget, Budget.id == BudgetStop.budget_id)
        .where(
            Budget.status == "active",
            Budget.hard.is_(True),
            Budget.version == BudgetStop.budget_version,
            BudgetStop.currency == c.currency,
            BudgetStop.window_end > now.date() - SLACK,
        )
        .order_by(BudgetStop.reached_at, BudgetStop.id)
    )
    for stop, b in rows:
        day = usage.today(b.time_zone, now)
        if (
            in_force(stop, b)
            and under(b, c)
            and stop.window_start <= day < stop.window_end
            and may_spend_in(c, day, stop.window_end)
        ):
            return Holding(stop, b)
    return None


async def listed(
    session: AsyncSession,
    *,
    budget_id: UUID | None = None,
    brand_ids: Sequence[UUID] | None = None,
    open_only: bool = False,
    limit: int = 100,
    offset: int = 0,
    now: datetime | None = None,
) -> list[Holding]:
    """Newest first. ``brand_ids``: only budgets of those brands or of the whole
    organization. ``open_only``: in force in today's window."""
    now = now or datetime.now(UTC)
    q = select(BudgetStop, Budget).join(Budget, Budget.id == BudgetStop.budget_id)
    if budget_id is not None:
        q = q.where(BudgetStop.budget_id == budget_id)
    if brand_ids is not None:
        q = q.where(or_(Budget.brand_id.is_(None), Budget.brand_id.in_(brand_ids)))
    if open_only:
        q = q.where(
            Budget.status == "active",
            Budget.hard.is_(True),
            Budget.version == BudgetStop.budget_version,
            BudgetStop.window_end > now.date() - SLACK,
        )
    rows = await session.execute(
        q.order_by(BudgetStop.reached_at.desc(), BudgetStop.id).limit(limit).offset(offset)
    )
    out = [Holding(stop, b) for stop, b in rows]
    if open_only:
        out = [
            h
            for h in out
            if h.stop.window_start <= usage.today(h.budget.time_zone, now) < h.stop.window_end
        ]
    return out


StopState = Literal["holding", "lifted"]


async def state(
    session: AsyncSession, c: AdCampaign, now: datetime | None = None
) -> StopState | None:
    """For a campaign a hard budget paused (its reason says so): ``holding`` while a reached
    hard budget still keeps it paused, ``lifted`` once none does (the budget was raised or
    changed, or its window is over). Nothing resumes on its own: a resume is a decision.
    None for any other campaign."""
    return (await shown(session, c, now))[0]


async def shown(
    session: AsyncSession, c: AdCampaign, now: datetime | None = None
) -> tuple[StopState | None, str | None]:
    """A campaign's hard-budget state (``state``) and the reason it shows. While a reached
    budget holds it, the reason is written again from that stop's own numbers, so a pause
    stored before reasons were worded for people (ISO days, "INR 51,883.81") reads like a
    new one. Once lifted, ``lifted_reason``; for any other campaign its stored reason."""
    if c.status != "paused" or not (c.reason or "").startswith(PAUSED_PREFIX):
        return None, c.reason
    h = await holding(session, c, now)
    if h is None:
        return "lifted", lifted_reason(c)
    return "holding", asker(h.stop, h.budget).paused_reason


def lifted_reason(c: AdCampaign) -> str:
    """What a campaign paused by a hard budget says once the budget no longer holds it."""
    name = (c.reason or "")[len(PAUSED_PREFIX) :].split(SPENT_UNTIL, 1)[0].strip()
    which = f"the hard budget {name}" if name else "a hard budget"
    return (
        f"Paused when {which} was spent. That budget no longer holds it (it was raised or "
        "changed, or its period is over): you can resume it now. It stays paused until you do."
    )
