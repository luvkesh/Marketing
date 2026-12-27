"""Budget scenarios (backlog H.4.1, H.4.2): "what if I move ₹1 lakh to Google?".

The history is the brand's own: spend per channel and day from the spend ledger
(``spend_record``, one currency) and the count the platforms reported per channel and day
(``mos.measurement.daily``). Each channel gets a response curve (``curves``, in code). A
scenario starts from the baseline (each channel's spend over the last ``BASELINE_DAYS``
days, as a daily rate, over the horizon) and either moves an amount from one channel to
another or sets a new split. Every forecast is a ``MetricValue`` classified ``forecast``
with its low and high, and names the curve it used; a channel without a curve is
``unavailable`` with the reason, never zero. Platform-reported conversions are never added
across platforms, so a conversions scenario has no total.

A scenario is saved with its inputs and result. It never changes a budget: applying a plan
goes through the budget routes, with their permissions and step-up.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget.models import MAX_LIMIT_MINOR, SpendRecord
from mos.budget_planner import curves
from mos.budget_planner.models import MAX_HORIZON, BudgetScenario
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.customers.groups import brand_zone
from mos.measurement import daily
from mos.measurement.values import MetricValue
from mos.tenancy.models import Brand

Metric = Literal["clicks", "conversions", "impressions"]
BASELINE_DAYS: Final = 28
MAX_CHANNELS: Final = 10
CREATED: Final = "budget_scenario.created"
NO_TOTAL: Final = (
    "Each platform counts its own conversions by its own rules, so they are never added "
    "across platforms."
)
ChannelKey = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_]*$")]


class MoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_channel: ChannelKey | None = Field(
        default=None, description="Where the money comes from; empty: new money."
    )
    to_channel: ChannelKey
    amount_minor: int = Field(gt=0, le=MAX_LIMIT_MINOR, description="Over the whole horizon.")

    @model_validator(mode="after")
    def _two(self) -> "MoveIn":
        if self.from_channel == self.to_channel:
            raise ValueError("move between two different channels")
        return self


class AllocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: ChannelKey
    amount_minor: int = Field(ge=0, le=MAX_LIMIT_MINOR, description="Over the whole horizon.")


class ScenarioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="Budget plan", min_length=1, max_length=200)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    metric: Metric = "clicks"
    horizon_days: int = Field(default=30, ge=7, le=MAX_HORIZON)
    history_days: int = Field(default=56, ge=BASELINE_DAYS, le=180)
    realm: Literal["live", "demo"] = "live"
    move: MoveIn | None = None
    plan: list[AllocationIn] | None = Field(default=None, min_length=1, max_length=MAX_CHANNELS)

    @model_validator(mode="after")
    def _one(self) -> "ScenarioIn":
        if (self.move is None) == (self.plan is None):
            raise ValueError("give either a move or a plan")
        if self.plan is not None and len({a.channel for a in self.plan}) != len(self.plan):
            raise ValueError("each channel once in a plan")
        return self


# --- history ------------------------------------------------------------------------------------


async def history_window(session: AsyncSession, brand_id: UUID, days: int) -> tuple[date, date]:
    """``days`` whole days up to yesterday in the brand's time zone."""
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    last = datetime.now(UTC).astimezone(brand_zone(brand)).date() - timedelta(days=1)
    return last - timedelta(days=days - 1), last


async def spend_by_channel(
    session: AsyncSession, brand_id: UUID, currency: str, first: date, last: date, realm: str
) -> dict[str, dict[date, int]]:
    rows = await session.execute(
        select(SpendRecord.channel, SpendRecord.day, func.sum(SpendRecord.amount_minor))
        .where(
            SpendRecord.brand_id == brand_id,
            SpendRecord.currency == currency,
            SpendRecord.data_realm == realm,
            SpendRecord.day >= first,
            SpendRecord.day <= last,
        )
        .group_by(SpendRecord.channel, SpendRecord.day)
    )
    out: dict[str, dict[date, int]] = {}
    for channel, day, amount in rows:
        out.setdefault(str(channel), {})[day] = int(amount)
    return out


async def curves_for(
    session: AsyncSession,
    brand_id: UUID,
    currency: str,
    metric: Metric,
    first: date,
    last: date,
    realm: str,
    extra: list[str] | None = None,
) -> tuple[dict[str, curves.Curve | curves.NoCurve], dict[str, dict[date, int]]]:
    spend = await spend_by_channel(session, brand_id, currency, first, last, realm)
    counts = await daily.by_channel(session, brand_id, metric, first, last, realm=realm)
    found: dict[str, curves.Curve | curves.NoCurve] = {}
    for channel in sorted(set(spend) | set(extra or [])):
        found[channel] = curves.fit(channel, spend.get(channel, {}), counts.get(channel, {}))
    return found, spend


def curve_json(c: curves.Curve | curves.NoCurve) -> dict[str, Any]:
    if isinstance(c, curves.NoCurve):
        return {
            "channel": c.channel,
            "status": "unavailable",
            "reason": c.reason,
            "days": c.days,
            "method": curves.METHOD,
        }
    return {
        "channel": c.channel,
        "status": "ok",
        "reason": None,
        "days": c.days,
        "method": curves.METHOD,
        "quality": c.quality,
        "r2": f"{c.r2:.3f}",
        "returns": f"{c.b:.3f}",
        "first_day": c.first_day.isoformat(),
        "last_day": c.last_day.isoformat(),
        "min_daily_minor": c.min_daily_minor,
        "max_daily_minor": c.max_daily_minor,
        "notes": list(c.notes),
    }


# --- scenarios ----------------------------------------------------------------------------------


def _value(
    metric: str,
    channel: str | None,
    found: curves.Forecast | None,
    reason: str | None,
    period: tuple[date, date],
    realm: str,
    quality: str | None = None,
) -> MetricValue:
    context = {"method": curves.METHOD}
    if channel is not None:
        context["channel"] = channel
    if found is None:
        return MetricValue(
            kpi=f"forecast_{metric}",
            version=1,
            status="unavailable",
            value=None,
            unit="count",
            classification="unavailable",
            reason=reason,
            context=context,
            period=period,
            data_realm=realm,
        )
    context.update({"low": str(found.low), "high": str(found.high)})
    if quality is not None:
        context["quality"] = quality
    return MetricValue(
        kpi=f"forecast_{metric}",
        version=1,
        status="ok",
        value=str(found.mid),
        unit="count",
        classification="forecast",
        notes=list(found.notes),
        context=context,
        period=period,
        data_realm=realm,
    )


def baseline(spend: dict[str, dict[date, int]], last: date, horizon: int) -> dict[str, int]:
    """Each channel's spend over the last ``BASELINE_DAYS`` days, as a rate over the horizon
    (whole minor units, rounded down)."""
    since = last - timedelta(days=BASELINE_DAYS - 1)
    out = {}
    for channel, days in spend.items():
        total = sum(v for d, v in days.items() if d >= since)
        out[channel] = total * horizon // BASELINE_DAYS
    return out


def planned(body: ScenarioIn, base: dict[str, int]) -> dict[str, int]:
    if body.plan is not None:
        return {a.channel: a.amount_minor for a in body.plan}
    move = body.move
    assert move is not None  # noqa: S101 (one of the two, validated)
    out = dict(base)
    if move.from_channel is not None:
        have = out.get(move.from_channel, 0)
        if move.amount_minor > have:
            raise ProblemError(
                422,
                "not_enough_spend",
                f"{move.from_channel} spends about {have} over these days, less than the move",
            )
        out[move.from_channel] = have - move.amount_minor
    out[move.to_channel] = out.get(move.to_channel, 0) + move.amount_minor
    return out


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: ScenarioIn
) -> BudgetScenario:
    first, last = await history_window(session, brand_id, body.history_days)
    asked = [a.channel for a in body.plan or []]
    if body.move is not None:
        asked += [c for c in (body.move.from_channel, body.move.to_channel) if c]
    found, spend = await curves_for(
        session, brand_id, body.currency, body.metric, first, last, body.realm, asked
    )
    base = baseline(spend, last, body.horizon_days)
    plan = planned(body, base)
    start = last + timedelta(days=1)
    period = (start, start + timedelta(days=body.horizon_days - 1))
    channels = []
    totals: dict[str, list[curves.Forecast]] = {"baseline": [], "planned": []}
    missing: dict[str, list[str]] = {"baseline": [], "planned": []}
    for channel in sorted(set(base) | set(plan)):
        curve = found.get(channel) or curves.fit(channel, {}, {})
        row: dict[str, Any] = {
            "channel": channel,
            "baseline_minor": base.get(channel, 0),
            "planned_minor": plan.get(channel, 0),
            "curve": curve_json(curve),
        }
        for which, amount in (
            ("baseline", base.get(channel, 0)),
            ("planned", plan.get(channel, 0)),
        ):
            if which == "baseline" and channel not in spend:
                # No spend at all in the history: the baseline is unknown, not "no spend".
                missing[which].append(channel)
                why = (
                    f"No {body.currency} spend for {channel} from {first} to {last}, "
                    "so there is no baseline to forecast."
                )
                mv = _value(body.metric, channel, None, why, period, body.realm)
                value = None
            elif isinstance(curve, curves.NoCurve):
                value = (
                    curves.Forecast(0, 0, 0, ["No spend, so nothing is forecast."])
                    if amount == 0
                    else None
                )
                if value is None:
                    missing[which].append(channel)
                mv = _value(body.metric, channel, value, curve.reason, period, body.realm)
            else:
                value = curves.forecast(curve, amount, body.horizon_days)
                mv = _value(body.metric, channel, value, None, period, body.realm, curve.quality)
            if value is not None:
                totals[which].append(value)
            row[f"{which}_forecast"] = mv.model_dump(mode="json")
        channels.append(row)
    result: dict[str, Any] = {"method": curves.METHOD, "channels": channels}
    for which in ("baseline", "planned"):
        reason = None
        summed = None
        if body.metric == "conversions":
            reason = NO_TOTAL
        elif missing[which]:
            reason = f"No curve for {', '.join(missing[which])}, so there is no total."
        elif not channels:
            reason = f"No spend in {body.currency} in the history and none planned."
        else:
            parts = totals[which]
            notes = sorted({n for p in parts for n in p.notes})
            summed = curves.Forecast(
                sum(p.mid for p in parts),
                sum(p.low for p in parts),
                sum(p.high for p in parts),
                notes,
            )
        result[f"{which}_total"] = _value(
            body.metric, None, summed, reason, period, body.realm
        ).model_dump(mode="json")
    result["baseline_total_minor"] = sum(base.values())
    result["planned_total_minor"] = sum(plan.values())
    saved = BudgetScenario(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=" ".join(body.name.split()),
        currency=body.currency,
        metric=body.metric,
        horizon_days=body.horizon_days,
        history_first=first,
        history_last=last,
        method=curves.METHOD,
        inputs=body.model_dump(mode="json", exclude={"name"}),
        result=result,
        data_realm=body.realm,
        created_by=ctx.user_id,
    )
    session.add(saved)
    await session.flush()
    await audit.record(
        session,
        ctx,
        CREATED,
        "budget_scenario",
        saved.id,
        {"brand_id": str(brand_id), "metric": body.metric, "channels": len(channels)},
    )
    await session.refresh(saved)
    return saved


async def get(session: AsyncSession, brand_id: UUID, scenario_id: UUID) -> BudgetScenario:
    row = await session.get(BudgetScenario, scenario_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("budget scenario")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, limit: int, offset: int
) -> list[BudgetScenario]:
    rows = await session.scalars(
        select(BudgetScenario)
        .where(BudgetScenario.brand_id == brand_id)
        .order_by(BudgetScenario.created_at.desc(), BudgetScenario.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)
