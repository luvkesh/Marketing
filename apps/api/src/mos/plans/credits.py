"""Credits (backlog 9.2.4, OD-03): what an organization on a priced plan has left to spend
on AI work, kept as an append-only ledger and counted in code.

Only organizations on a plan made from the price list (``starter_v1`` and so on) are
metered; any other plan (``unlimited``, an operator's own) has no credits and ``spend`` does
nothing for it, so nothing changes for an organization until it is put on a priced plan.

- A **grant** adds credits: the plan's credits for a UTC calendar month (they end with the
  month), a pack or the trial (they last as the operator says), or an adjustment.
- A **spend** pays for one action at the price list's price, from the grants that end
  soonest first. It is refused with 409 ``credits_exhausted`` (the balance, the price and the
  action) when the balance cannot pay for all of it; nothing is taken then.

Every grant and spend carries a key and is made once: asking again with the same key
returns what was made the first time. Writes for one organization are serialised by a
lock, so two spends cannot both take the last credits. A **refund** gives a spend's credits
back as grants that end when the grants they came from end (work that was paid for and
then not done: a refused image, a video the provider failed). The balance is always the
ledger's sum, never a counter kept on the side.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import and_, case, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.plans import price_list, service
from mos.plans.models import CreditEntry
from mos.plans.price_list import Action, PlanPrice, PriceList

Source = Literal["plan", "pack", "trial", "adjustment"]
OPERATOR_SOURCES: tuple[Source, ...] = ("pack", "trial", "adjustment")
# A refund is a grant keyed ``refund:<spend key>:<grant it came from>``.
REFUND: str = "refund:"


@dataclass(frozen=True)
class GrantLeft:
    grant: CreditEntry
    left: int


@dataclass(frozen=True)
class Status:
    """``plan`` is None for an organization that is not metered (then nothing else counts)."""

    plan: PlanPrice | None
    prices: PriceList
    grants: list[GrantLeft]

    @property
    def balance(self) -> int:
        return sum(g.left for g in self.grants)


def priced(plan_key: str, prices: PriceList | None = None) -> PlanPrice | None:
    """The price list's plan a catalogue key was made from (in any published version), or
    None."""
    lists = (prices,) if prices is not None else price_list.every()
    return next(
        (p for prices in lists for p in prices.plans if prices.catalogue_key(p) == plan_key),
        None,
    )


def month_of(now: datetime) -> tuple[datetime, datetime]:
    """The UTC calendar month holding ``now``: its start and the next month's start."""
    now = now.astimezone(UTC)
    start = datetime(now.year, now.month, 1, tzinfo=UTC)
    end = datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=UTC)
    return start, end


async def _lock(session: AsyncSession, org_id: UUID) -> None:
    """Serialise one organization's credit writes until the transaction ends. The audit
    log's lock is taken first, always in that order, so a transaction that already wrote
    an audit event and one that is about to cannot wait on each other."""
    for key in (f"audit:{org_id}", f"mos.credits:{org_id}"):
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": key}
        )


def _platform(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="platform", actor_id=None)


async def _left(session: AsyncSession, org_id: UUID, now: datetime) -> list[GrantLeft]:
    """Grants that have not ended, soonest to end first, with what is left of each."""
    spent = (
        select(CreditEntry.grant_id, func.sum(CreditEntry.credits).label("spent"))
        .where(CreditEntry.organization_id == org_id, CreditEntry.kind == "spend")
        .group_by(CreditEntry.grant_id)
        .subquery()
    )
    rows = await session.execute(
        select(CreditEntry, func.coalesce(spent.c.spent, 0))
        .outerjoin(spent, spent.c.grant_id == CreditEntry.id)
        .where(
            CreditEntry.organization_id == org_id,
            CreditEntry.kind == "grant",
            (CreditEntry.expires_at.is_(None)) | (CreditEntry.expires_at > now),
        )
        .order_by(CreditEntry.expires_at.asc().nulls_last(), CreditEntry.created_at, CreditEntry.id)
    )
    return [GrantLeft(grant, grant.credits - int(taken)) for grant, taken in rows.all()]


async def grant(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    credits: int,
    source: Source,
    key: str,
    expires_at: datetime | None,
    by: str,
    note: str | None = None,
    refuse_ended: bool = False,
    now: datetime | None = None,
) -> CreditEntry:
    """Add credits once per ``key``. The caller has set the tenant to the organization.

    With ``refuse_ended`` (an operator's grant), a new grant whose ``expires_at`` is not
    after ``now`` is refused: it would be listed as added but never count. The same key
    again still returns the first grant. Refunds to a grant that has ended are allowed (they
    give back nothing usable, as the grant itself)."""
    if credits < 1:
        raise ProblemError(422, "validation_failed", "a grant adds at least one credit")
    await _lock(session, ctx.org_id)
    existing = await session.scalar(
        select(CreditEntry).where(
            CreditEntry.organization_id == ctx.org_id,
            CreditEntry.kind == "grant",
            CreditEntry.key == key,
        )
    )
    if existing is not None:
        return existing
    if refuse_ended and expires_at is not None and expires_at <= (now or datetime.now(UTC)):
        raise ProblemError(
            422,
            "validation_failed",
            "these credits would end before they are given: set expires_at later, or leave it out",
        )
    row = CreditEntry(
        organization_id=ctx.org_id,
        kind="grant",
        credits=credits,
        key=key,
        source=source,
        expires_at=expires_at,
        price_list_version=price_list.load().version,
        note=note,
        created_by=by,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "credits.granted",
        "credit_entry",
        row.id,
        {
            "credits": credits,
            "source": source,
            "key": key,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "by": by,
        },
    )
    return row


async def _plan_of(session: AsyncSession, org_id: UUID) -> PlanPrice | None:
    return priced((await service.current(session, org_id)).plan.key)


async def _grant_month(session: AsyncSession, org_id: UUID, plan: PlanPrice, now: datetime) -> None:
    """The plan's credits for this month, once a month whatever the plan (an organization
    that changes plan mid month keeps the month's first grant; the difference is settled
    with payments, backlog 9.2.3)."""
    if plan.credits_month < 1:
        return
    start, end = month_of(now)
    there = await session.scalar(
        select(CreditEntry.id).where(
            CreditEntry.organization_id == org_id,
            CreditEntry.kind == "grant",
            CreditEntry.key == f"plan:{start:%Y-%m}",
        )
    )
    if there is not None:
        return  # the usual case: nothing to write, so no lock is taken
    await grant(
        session,
        _platform(org_id),
        credits=plan.credits_month,
        source="plan",
        key=f"plan:{start:%Y-%m}",
        expires_at=end,
        by="plan",
        note=plan.name,
    )


async def status(session: AsyncSession, ctx: OrgContext, now: datetime | None = None) -> Status:
    """The organization's credits now. For a metered organization this first makes the
    month's plan grant if it is not there yet (it is owed from the month's first moment)."""
    now = now or datetime.now(UTC)
    prices = price_list.load()
    plan = await _plan_of(session, ctx.org_id)
    if plan is None:
        return Status(None, prices, [])
    await _grant_month(session, ctx.org_id, plan, now)
    return Status(plan, prices, await _left(session, ctx.org_id, now))


def _exhausted(action: Action, price: int, balance: int, plan: PlanPrice) -> ProblemError:
    return ProblemError(
        409,
        "credits_exhausted",
        f"this needs {price} credits and {balance} are left",
        {"action": action, "price": price, "balance": balance, "plan": plan.key},
    )


async def require(
    session: AsyncSession,
    ctx: OrgContext,
    action: Action,
    *,
    units: int = 1,
    now: datetime | None = None,
) -> bool:
    """Whether the organization is metered, refusing with 409 ``credits_exhausted`` when its
    balance cannot pay for ``units`` of ``action``. Takes nothing and holds no lock, so it
    is the check to make before slow work (a picture, a video) that ``spend`` pays for once
    the work is done; two actions racing for the last credits are settled by ``spend``."""
    now_ = now or datetime.now(UTC)
    current = await status(session, ctx, now_)
    if current.plan is None:
        return False
    price = current.prices.actions[action] * units
    if current.balance < price:
        raise _exhausted(action, price, current.balance, current.plan)
    return True


async def spend(
    session: AsyncSession,
    ctx: OrgContext,
    action: Action,
    *,
    key: str,
    by: str,
    units: int = 1,
    now: datetime | None = None,
) -> list[CreditEntry] | None:
    """Pay for ``units`` of ``action``: before quick work starts, or once slow work is done
    after ``require`` let it start. None: the organization is not
    metered. Refused with 409 ``credits_exhausted`` when the balance cannot pay; the same
    ``key`` again returns the first spend and takes nothing more."""
    if units < 1:
        raise ProblemError(422, "validation_failed", "a spend pays for at least one unit")
    now = now or datetime.now(UTC)
    plan = await _plan_of(session, ctx.org_id)
    if plan is None:
        return None
    await _lock(session, ctx.org_id)
    done = list(
        (
            await session.scalars(
                select(CreditEntry)
                .where(
                    CreditEntry.organization_id == ctx.org_id,
                    CreditEntry.kind == "spend",
                    CreditEntry.key == key,
                )
                .order_by(CreditEntry.created_at, CreditEntry.id)
            )
        ).all()
    )
    if done:
        return done
    await _grant_month(session, ctx.org_id, plan, now)
    prices = price_list.load()
    price = prices.actions[action] * units
    grants = await _left(session, ctx.org_id, now)
    balance = sum(g.left for g in grants)
    if balance < price:
        raise _exhausted(action, price, balance, plan)
    rows: list[CreditEntry] = []
    owed = price
    for g in grants:
        take = min(g.left, owed)
        if take < 1:
            continue
        rows.append(
            CreditEntry(
                organization_id=ctx.org_id,
                kind="spend",
                credits=take,
                key=key,
                action=action,
                grant_id=g.grant.id,
                price_list_version=prices.version,
                created_by=by,
            )
        )
        owed -= take
        if owed == 0:
            break
    session.add_all(rows)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "credits.spent",
        "credit_entry",
        rows[0].id,
        {"action": action, "units": units, "credits": price, "key": key, "left": balance - price},
    )
    return rows


async def paid(session: AsyncSession, org_id: UUID, key: str) -> bool:
    """Whether the spend ``key`` was made (refunded or not)."""
    found = await session.scalar(
        select(CreditEntry.id).where(
            CreditEntry.organization_id == org_id,
            CreditEntry.kind == "spend",
            CreditEntry.key == key,
        )
    )
    return found is not None


async def refund(session: AsyncSession, ctx: OrgContext, *, key: str, by: str, reason: str) -> int:
    """Give back what the spend ``key`` took, once: one grant per spend row, ending when
    the grant it came from ends. Returns the credits given back by this call (0 when there
    was no such spend or it was refunded before)."""
    await _lock(session, ctx.org_id)
    rows = (
        await session.scalars(
            select(CreditEntry)
            .where(
                CreditEntry.organization_id == ctx.org_id,
                CreditEntry.kind == "spend",
                CreditEntry.key == key,
            )
            .order_by(CreditEntry.created_at, CreditEntry.id)
        )
    ).all()
    back = 0
    for row in rows:
        refund_key = f"refund:{key}:{row.grant_id}"
        done = await session.scalar(
            select(CreditEntry.id).where(
                CreditEntry.organization_id == ctx.org_id,
                CreditEntry.kind == "grant",
                CreditEntry.key == refund_key,
            )
        )
        if done is not None:
            continue
        source = await session.get(CreditEntry, row.grant_id)
        await grant(
            session,
            ctx,
            credits=row.credits,
            source="adjustment",
            key=refund_key,
            expires_at=source.expires_at if source is not None else None,
            by=by,
            note=reason,
        )
        back += row.credits
    return back


def is_refund(g: CreditEntry) -> bool:
    return g.kind == "grant" and g.key.startswith(REFUND)


def _refunded_from(g: CreditEntry) -> UUID | None:
    """The grant a refund grant gives credits back to, or None for any other grant."""
    if not is_refund(g):
        return None
    try:
        return UUID(g.key.rsplit(":", 1)[1])
    except ValueError:
        return None


def by_source(grants: list[GrantLeft]) -> list[GrantLeft]:
    """The grants as people see where their credits come from: a refund is not a new
    source, so what is left of it counts with the grant its credits came from (it ends
    when that grant ends). A refund whose grant is not listed stays a line of its own."""
    listed = {g.grant.id: i for i, g in enumerate(grants)}
    shown = [g for g in grants if _refunded_from(g.grant) not in listed]
    index = {g.grant.id: i for i, g in enumerate(shown)}
    for g in grants:
        origin = _refunded_from(g.grant)
        if origin is not None and origin in listed:
            i = index[origin]
            shown[i] = GrantLeft(shown[i].grant, shown[i].left + g.left)
    return shown


@dataclass(frozen=True)
class Activity:
    """One line of the latest activity: one spend (however many grants paid it), one
    grant, or one refund (all it gave back for one spend), with the action it paid or
    gave back for."""

    kind: Literal["grant", "spend"]
    credits: int
    source: str | None
    action: str | None
    created_at: datetime
    refund: bool


async def recent(session: AsyncSession, org_id: UUID, limit: int = 20) -> list[Activity]:
    """The latest ``limit`` activities, newest first. A spend paid from two grants is
    two ledger rows with one key, and is one activity; so is its refund."""
    refund = and_(CreditEntry.kind == "grant", CreditEntry.key.startswith(REFUND))
    group = case(
        (refund, func.regexp_replace(CreditEntry.key, ":[^:]*$", "")), else_=CreditEntry.key
    ).label("group")
    at = func.max(CreditEntry.created_at).label("at")
    rows = (
        await session.execute(
            select(
                CreditEntry.kind,
                group,
                func.sum(CreditEntry.credits),
                func.max(CreditEntry.source),
                func.max(CreditEntry.action),
                at,
            )
            .where(CreditEntry.organization_id == org_id)
            .group_by(CreditEntry.kind, group)
            .order_by(at.desc(), group.desc())
            .limit(limit)
        )
    ).all()
    spent = [str(r[1]).removeprefix(REFUND) for r in rows if str(r[1]).startswith(REFUND)]
    actions: dict[str, str | None] = {}
    if spent:
        found = await session.execute(
            select(CreditEntry.key, CreditEntry.action).where(
                CreditEntry.organization_id == org_id,
                CreditEntry.kind == "spend",
                CreditEntry.key.in_(spent),
            )
        )
        actions = {key: action for key, action in found.all()}
    out: list[Activity] = []
    for kind, g, total, source, action, at in rows:
        back = kind == "grant" and str(g).startswith(REFUND)
        out.append(
            Activity(
                kind=kind,
                credits=int(total),
                source=source,
                action=actions.get(str(g).removeprefix(REFUND)) if back else action,
                created_at=at,
                refund=back,
            )
        )
    return out
