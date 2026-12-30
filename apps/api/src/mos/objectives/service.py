from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.money import exponent
from mos.measurement.registry import registry
from mos.objectives.models import BusinessObjective, KpiTarget, ObjectiveWeight, ObjectiveWeightSet
from mos.objectives.weights import WeightError, display_percentages, normalize


def validate_target(fields: dict[str, Any]) -> None:
    spec = registry().get(fields["kpi_key"])
    if spec is None:
        known = [k.key for k in registry().latest()]
        raise ProblemError(422, "unknown_kpi", f"unknown KPI '{fields['kpi_key']}'", known)
    baseline, target, floor = (
        fields.get("baseline_value"),
        fields["target_value"],
        fields.get("floor_value"),
    )
    if baseline is None and not fields.get("baseline_unavailable_reason"):
        raise ProblemError(
            422,
            "baseline_required",
            "give a baseline, or say why it is unavailable (it is never assumed to be 0)",
        )
    if baseline is not None and fields.get("baseline_unavailable_reason"):
        raise ProblemError(
            422, "validation_failed", "baseline and unavailable reason are exclusive"
        )
    if spec.unit == "percent":
        # A share of something: 0 to 100%, or -100 to 100% for a difference such as net
        # sentiment (the formula subtracts). A conversion rate of 150% is a typo.
        low = Decimal(-100) if " - " in spec.formula else Decimal(0)
        for name, value in (("baseline", baseline), ("target", target), ("floor", floor)):
            if value is not None and not low <= Decimal(value) <= 100:
                raise ProblemError(
                    422,
                    "percent_out_of_range",
                    f"{spec.name} is a percentage: the {name} must be between {low} and 100",
                    {"field": f"{name}_value", "min": str(low), "max": "100"},
                )
    higher = spec.direction == "higher_is_better"

    def better(a: Decimal, b: Decimal) -> bool:
        return a > b if higher else a < b

    if baseline is not None and not better(target, baseline):
        raise ProblemError(
            422,
            "target_not_an_improvement",
            f"{spec.key} is {spec.direction.replace('_', ' ')}; target must improve on baseline",
        )
    if floor is not None and better(floor, target):
        raise ProblemError(
            422, "floor_beyond_target", "the floor must not be better than the target"
        )
    currency = fields.get("currency")
    if spec.unit == "currency" and not currency:
        raise ProblemError(422, "currency_required", f"{spec.key} is a currency KPI")
    if spec.unit != "currency" and currency:
        raise ProblemError(
            422, "currency_not_money", "only a number that is money takes a currency"
        )
    if currency:
        # Money is whole minor units (CLAUDE.md rule 11): no fraction of a paisa or cent.
        places = exponent(currency)
        for value in (baseline, target, floor):
            if value is not None and _places(value) > places:
                limit = (
                    "are whole numbers"
                    if places == 0
                    else f"have at most {places} decimal{'' if places == 1 else 's'}"
                )
                raise ProblemError(422, "too_many_decimals", f"{currency} amounts {limit}")


def _places(value: Decimal | int | float | str) -> int:
    """How many decimals a value carries (trailing zeros do not count)."""
    exp = Decimal(str(value)).normalize().as_tuple().exponent
    return -exp if isinstance(exp, int) and exp < 0 else 0


def completeness(objective: BusinessObjective, targets: list[KpiTarget]) -> list[str]:
    """What PRD §3.4 requires and is still missing. Empty list = complete."""
    missing = []
    if not targets:
        missing.append("kpi_target")
    elif not any(t.is_primary for t in targets):
        missing.append("primary_kpi")
    # A target that says why it has no starting point is complete: the reason is the
    # alternative the form offers (a missing starting point is never taken as zero).
    if any(t.baseline_value is None and not t.baseline_unavailable_reason for t in targets):
        missing.append("baseline")
    if not objective.constraints:
        missing.append("operating_constraints")
    return missing


async def get_objective(
    session: AsyncSession, brand_id: UUID, objective_id: UUID
) -> BusinessObjective:
    obj = await session.get(BusinessObjective, objective_id)
    if obj is None or obj.brand_id != brand_id:
        raise not_found("objective")
    return obj


async def active_objectives(session: AsyncSession, brand_id: UUID) -> list[BusinessObjective]:
    """The brand's active goals, most important first."""
    rows = await session.scalars(
        select(BusinessObjective)
        .where(BusinessObjective.brand_id == brand_id, BusinessObjective.status == "active")
        .order_by(BusinessObjective.priority, BusinessObjective.name)
    )
    return list(rows)


async def targets_for(
    session: AsyncSession, objective_ids: list[UUID]
) -> dict[UUID, list[KpiTarget]]:
    out: dict[UUID, list[KpiTarget]] = {i: [] for i in objective_ids}
    if objective_ids:
        rows = await session.scalars(
            select(KpiTarget)
            .where(KpiTarget.objective_id.in_(objective_ids))
            .order_by(KpiTarget.kpi_key)
        )
        for t in rows:
            out[t.objective_id].append(t)
    return out


async def upsert_target(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    objective_id: UUID,
    fields: dict[str, Any],
) -> KpiTarget:
    await get_objective(session, brand_id, objective_id)
    validate_target(fields)
    target = await session.scalar(
        select(KpiTarget).where(
            KpiTarget.objective_id == objective_id, KpiTarget.kpi_key == fields["kpi_key"]
        )
    )
    if fields.get("is_primary"):
        others = await session.scalars(
            select(KpiTarget).where(KpiTarget.objective_id == objective_id, KpiTarget.is_primary)
        )
        for other in others:
            other.is_primary = False
    if target is None:
        target = KpiTarget(organization_id=ctx.org_id, objective_id=objective_id, **fields)
        session.add(target)
        action = "kpi_target.created"
    else:
        for k, v in fields.items():
            setattr(target, k, v)
        action = "kpi_target.updated"
    await session.flush()
    await audit.record(
        session,
        ctx,
        action,
        "kpi_target",
        target.id,
        {
            "objective_id": str(objective_id),
            "kpi_key": target.kpi_key,
            "baseline": str(target.baseline_value),
            "target": str(target.target_value),
        },
    )
    return target


async def remove_target(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, objective_id: UUID, kpi_key: str
) -> None:
    """Removes one target of a goal (a mistaken one, say). Audited with what it was."""
    await get_objective(session, brand_id, objective_id)
    target = await session.scalar(
        select(KpiTarget).where(
            KpiTarget.objective_id == objective_id, KpiTarget.kpi_key == kpi_key
        )
    )
    if target is None:
        raise not_found("target")
    data = {
        "objective_id": str(objective_id),
        "kpi_key": target.kpi_key,
        "baseline": str(target.baseline_value),
        "target": str(target.target_value),
        "was_primary": target.is_primary,
    }
    target_id = target.id
    await session.delete(target)
    await session.flush()
    await audit.record(session, ctx, "kpi_target.deleted", "kpi_target", target_id, data)


@dataclass(frozen=True)
class WeightView:
    version: int | None
    raw_total: int
    items: list[dict[str, Any]]


async def current_weights(session: AsyncSession, brand_id: UUID) -> WeightView:
    ws = await session.scalar(
        select(ObjectiveWeightSet).where(
            ObjectiveWeightSet.brand_id == brand_id, ObjectiveWeightSet.is_current
        )
    )
    if ws is None:
        return WeightView(None, 0, [])
    rows = (
        await session.execute(
            select(ObjectiveWeight, BusinessObjective.name)
            .join(BusinessObjective, BusinessObjective.id == ObjectiveWeight.objective_id)
            .where(ObjectiveWeight.weight_set_id == ws.id)
            .order_by(BusinessObjective.name)
        )
    ).all()
    shown = display_percentages({w.objective_id: w.normalized_weight for w, _ in rows})
    return WeightView(
        ws.version,
        ws.raw_total,
        [
            {
                "objective_id": w.objective_id,
                "objective_name": name,
                "raw_weight": w.raw_weight,
                "normalized_weight": w.normalized_weight,
                "display_percent": shown[w.objective_id],
            }
            for w, name in rows
        ],
    )


async def set_weights(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, raw: dict[UUID, int]
) -> WeightView:
    await session.execute(text("SELECT id FROM brand WHERE id = :b FOR UPDATE"), {"b": brand_id})
    active = set(
        (
            await session.scalars(
                select(BusinessObjective.id).where(
                    BusinessObjective.brand_id == brand_id, BusinessObjective.status == "active"
                )
            )
        ).all()
    )
    if set(raw) != active:
        raise ProblemError(
            422,
            "weights_must_cover_active_objectives",
            "give a weight for every active objective and nothing else",
            {
                "missing": sorted(map(str, active - set(raw))),
                "unexpected": sorted(map(str, set(raw) - active)),
            },
        )
    try:
        normalized = normalize(raw)
    except WeightError as exc:
        raise ProblemError(422, "invalid_weights", str(exc)) from exc

    previous = await session.scalar(
        select(ObjectiveWeightSet).where(
            ObjectiveWeightSet.brand_id == brand_id, ObjectiveWeightSet.is_current
        )
    )
    if previous is not None:
        previous.is_current = False
        await session.flush()
    ws = ObjectiveWeightSet(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        version=(previous.version + 1) if previous else 1,
        is_current=True,
        raw_total=sum(raw.values()),
        created_by_id=ctx.user_id,
    )
    session.add(ws)
    await session.flush()
    session.add_all(
        ObjectiveWeight(
            organization_id=ctx.org_id,
            weight_set_id=ws.id,
            objective_id=oid,
            raw_weight=raw[oid],
            normalized_weight=normalized[oid],
        )
        for oid in raw
    )
    await session.flush()
    await audit.record(
        session,
        ctx,
        "objective_weights.versioned",
        "objective_weight_set",
        ws.id,
        {
            "version": ws.version,
            "raw": {str(k): v for k, v in raw.items()},
            "normalized": {str(k): str(v) for k, v in normalized.items()},
        },
    )
    return await current_weights(session, brand_id)
