"""Plan features (backlog 9.2.5, OD-03): what an organization's plan includes beyond the work
every plan has, checked in code where the work starts. Only plans made from the price list
hold anything back; an organization on any other plan (the default ``unlimited``, a custom
one) has every feature, as before. Deterministic: the plan row and the price list decide."""

from typing import Final, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.errors import ProblemError
from mos.plans import price_list, service
from mos.plans.credits import priced
from mos.plans.price_list import Feature, PlanPrice

Gate = Feature | Literal["autopilot"]

NAMES: Final[dict[Gate, str]] = {
    "campaigns": "email and WhatsApp campaigns",
    "ads": "ads on Google and Meta",
    "insights": "competitor watch, review replies and the weekly review",
    "team_tools": "custom roles, saved reports and data export",
    "autopilot": "work that runs on a schedule",
}


def has(plan: PlanPrice, gate: Gate) -> bool:
    return plan.autopilot if gate == "autopilot" else gate in plan.features


def refusal(plan: PlanPrice, gate: Gate) -> ProblemError:
    """403 ``plan_feature_missing``, naming the plan and the plans that include it."""
    wider = [p.name for p in price_list.load().plans if has(p, gate)]
    where = f"; it is in {', '.join(wider)}" if wider else ""
    return ProblemError(
        403,
        "plan_feature_missing",
        f"the {plan.name} plan does not include {NAMES[gate]}{where}",
        {"feature": gate, "plan": plan.key, "included_in": wider},
    )


async def missing(session: AsyncSession, org_id: UUID, gate: Gate) -> ProblemError | None:
    """Why the organization's plan does not allow it, or None when it does."""
    plan = priced((await service.current(session, org_id)).plan.key)
    if plan is None or has(plan, gate):
        return None
    return refusal(plan, gate)


async def require(session: AsyncSession, org_id: UUID, gate: Gate) -> None:
    problem = await missing(session, org_id, gate)
    if problem is not None:
        raise problem
