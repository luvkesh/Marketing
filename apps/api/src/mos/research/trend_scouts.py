"""The trend scout: big events and viral trends ahead, with no source mapped (owner's ask
2026-12-21: "The AI should be smart enough to spot big trends even without any sources").

A person asks from the Studio; ``request`` records the run and its outbox event starts the
``TrendScout`` workflow (``mos.orchestration.trend_scout``). That runs ``d2.trend_scout`` with
what the brand is, where it sells and the festivals the app already shows, and ``record``
keeps the items it names: launches, award nights, big films, sporting events and viral
formats, for the world and the brand's countries. Nothing is read from outside and nothing
changes outside, so this is not an Action Gateway action. The agent names them from its own
knowledge, so the Studio shows each as the AI team's suggestion to check (an estimate,
never a measured trend), and a person keeps the ones they want as inspirations. Every write
is audited.
"""

from datetime import date, datetime
from typing import Any, Final
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import TrendScoutFindings, TrendScoutRequest
from mos.agents.registry import registry
from mos.audit import service as audit
from mos.brand import service as brand_service
from mos.catalog.models import Market
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.outbox import service as outbox
from mos.research.models import OPEN_TREND_SCOUT, TrendScout
from mos.tenancy.models import Brand, Organization

SCOUT: Final = "d2.trend_scout"
REQUESTED: Final = "research.trend_scout_requested"
HORIZON_DAYS: Final = 120
MAX_COUNTRIES: Final = 12


def scout_active() -> bool:
    return registry().get(SCOUT) is not None


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks the trend scout")
    return ctx.actor_id


async def request(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, realm: str
) -> TrendScout:
    """Asks the scout what is coming up. One run per brand at a time; refused when the
    scout has no active version yet (it needs its live evaluation first)."""
    who = _person(ctx)
    if "creative.write" not in ctx.permissions:
        raise ProblemError(403, "forbidden", "asking the trend scout needs 'creative.write'")
    if not scout_active():
        raise ProblemError(
            409, "scout_not_ready", "the trend scout is not switched on yet: it is being tested"
        )
    row = TrendScout(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        status="requested",
        requested_by=who,
        horizon_days=HORIZON_DAYS,
        items=[],
        data_realm=realm,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "scout_running", "your AI team is already looking: give it a minute"
        ) from None
    data = {"brand_id": str(brand_id), "horizon_days": HORIZON_DAYS}
    await audit.record(session, ctx, "research.trend_scout_requested", "trend_scout", row.id, data)
    await outbox.emit(session, ctx, REQUESTED, "trend_scout", row.id, data, brand_id=brand_id)
    return row


async def latest(session: AsyncSession, brand_id: UUID) -> TrendScout | None:
    return await session.scalar(
        select(TrendScout)
        .where(TrendScout.brand_id == brand_id)
        .order_by(TrendScout.created_at.desc(), TrendScout.id.desc())
        .limit(1)
    )


async def latest_found(session: AsyncSession, brand_id: UUID) -> TrendScout | None:
    return await session.scalar(
        select(TrendScout)
        .where(TrendScout.brand_id == brand_id, TrendScout.status == "found")
        .order_by(TrendScout.finished_at.desc(), TrendScout.id.desc())
        .limit(1)
    )


async def get(session: AsyncSession, scout_id: UUID) -> TrendScout:
    row = await session.get(TrendScout, scout_id)
    if row is None:
        raise not_found("trend scout")
    return row


def item(row: TrendScout, item_id: str) -> dict[str, Any] | None:
    return next((i for i in row.items if i.get("id") == item_id), None)


async def _countries(session: AsyncSession, brand_id: UUID, org_id: UUID) -> list[str]:
    """The brand's markets (active or planned), else the organization's own country."""
    rows = await session.scalars(
        select(Market.country)
        .where(Market.brand_id == brand_id, Market.status.in_(("active", "planned")))
        .order_by(Market.created_at, Market.id)
    )
    countries = list(dict.fromkeys(rows))[:MAX_COUNTRIES]
    if countries:
        return countries
    org = await session.get(Organization, org_id)
    return [org.country] if org is not None else []


async def scout_input(
    session: AsyncSession, row: TrendScout, today: date, known: list[str]
) -> TrendScoutRequest:
    """What the brand is (its business answers), where it sells, today and the festivals
    and seasons the app already shows (``known``)."""
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    profile = await brand_service.current_profile(session, row.brand_id)
    content: dict[str, Any] = profile.content if profile is not None else {}
    industry = content.get("industry") or content.get("business_category")
    summary = content.get("products_and_services_summary")
    languages = [str(x)[:50] for x in content.get("languages") or [] if x][:10]
    return TrendScoutRequest(
        brand_name=brand.name[:200],
        industry=str(industry)[:200] if industry else None,
        business_summary=str(summary)[:1000] if summary else None,
        countries=await _countries(session, row.brand_id, row.organization_id),
        languages=languages,
        today=today,
        horizon_days=row.horizon_days,
        known=list(dict.fromkeys(k[:200] for k in known))[:60],
    )


async def _locked(session: AsyncSession, scout_id: UUID) -> TrendScout:
    row = await session.get(TrendScout, scout_id, with_for_update=True)
    if row is None:
        raise not_found("trend scout")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, scout_id: UUID, instance_id: UUID
) -> TrendScout:
    row = await _locked(session, scout_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the scout is already looking")
    row.status = "scouting"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.trend_scout_started",
        "trend_scout",
        row.id,
        {"brand_id": str(row.brand_id), "workflow_instance_id": str(instance_id)},
    )
    return row


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    scout_id: UUID,
    execution_id: UUID,
    output: TrendScoutFindings,
    issues: list[dict[str, Any]],
    now: datetime,
) -> TrendScout:
    """Keeps what the scout named, each item with its own id. Items its checks flagged as
    already shown by the app are left out (blocking issues never reach here)."""
    row = await _locked(session, scout_id)
    if row.status not in OPEN_TREND_SCOUT:
        raise ProblemError(409, "trend_scout_closed", "the scout already answered")
    known = {
        int(path.split("[", 1)[1].split("]", 1)[0])
        for issue in issues
        if issue.get("code") == "already_known"
        and (path := str(issue.get("path", ""))).startswith("items[")
    }
    kept = [
        {"id": str(uuid4()), **i.model_dump(mode="json")}
        for n, i in enumerate(output.items)
        if n not in known
    ]
    row.status = "found"
    row.agent_execution_id = execution_id
    row.summary = output.summary[:1000]
    row.knowledge_note = output.knowledge_note[:500]
    row.items = kept
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.trend_scout_found",
        "trend_scout",
        row.id,
        {
            "brand_id": str(row.brand_id),
            "agent_execution_id": str(execution_id),
            "items": len(kept),
            "left_out": len(known),
            "confidence": output.confidence,
        },
    )
    return row


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, scout_id: UUID, reason: str, now: datetime
) -> TrendScout:
    """The scout could not run or gave no usable answer: a person can ask again."""
    row = await _locked(session, scout_id)
    if row.status not in OPEN_TREND_SCOUT:
        return row
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.trend_scout_failed",
        "trend_scout",
        row.id,
        {"brand_id": str(row.brand_id), "reason": row.reason},
    )
    return row
