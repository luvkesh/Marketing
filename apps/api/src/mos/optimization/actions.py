"""An optimization decision asked of the Action Gateway (backlog 8.4.1, P8 exit criterion 3).

A ``change`` decision whose sufficiency gate passed is carried out as an ``ad_decision``
that the optimization engine asks for itself (``mos.ads.decisions.request_as_agent``): the
gateway decides as the agent ``mos.ads.routine.ENGINE`` of ``paid_media``, with the routine
rule checked in code (``mos.ads.routine``). Below L4 it waits for a person (or is kept as
advice at L1); at L4 a routine one runs and anything else waits for an approval; at L5 the
gateway still applies policy rules, hard budgets, ``first_spend`` and the always-human
list. The AdDecision workflow then runs it like any other decision.

Refused before anything is asked (409): a decision that is not ``proposed`` or not a
``change``, whose gate did not pass, that is no longer the campaign's newest, older than
``MAX_AGE``, whose stored inputs no longer replay to the same choice, or whose choice is
not a pause or a budget change (keep and swap are never asked for).
"""

import re
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import campaigns
from mos.ads import decisions as ad_decisions
from mos.ads.models import MAX_DATA_REFS, AdCampaign, AdDecision
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.measurement.registry import registry
from mos.optimization.models import OptimizationDecision
from mos.optimization.scoring import get_decision, replay

REQUESTED: Final = "optimization.decision.requested"
MAX_AGE: Final = timedelta(hours=24)
KINDS: Final[dict[str, Literal["pause", "budget_change"]]] = {
    "pause": "pause",
    "scale_up": "budget_change",
    "scale_down": "budget_change",
}


def _refuse(code: str, message: str) -> ProblemError:
    return ProblemError(409, code, message)


def new_budget(current_minor: int, multiplier: str) -> int:
    """The campaign's budget times the candidate's multiplier, in whole minor units."""
    return int((Decimal(current_minor) * Decimal(multiplier)).to_integral_value(ROUND_HALF_EVEN))


def expected_of(d: OptimizationDecision) -> dict[str, Any]:
    """The ad decision's expected outcome from the optimization decision's: a pause expects
    no spend; a budget change expects its first forecast KPI to reach the forecast."""
    if d.chosen == "pause":
        return {"kpi_key": "ad_spend", "direction": "at_most", "target": "0", "within_days": 7}
    reg = registry()
    expected = d.expected_outcome or {}
    for k in expected.get("kpis", []):
        value = (k.get("expected") or {}).get("value")
        kpi = reg.get(str(k.get("kpi_key")))
        if value is None or kpi is None:
            continue
        target = format(Decimal(value).quantize(Decimal("0.000001")), "f")
        if not re.match(campaigns.TARGET, target):
            continue
        direction = "at_least" if kpi.direction == "higher_is_better" else "at_most"
        return {
            "kpi_key": kpi.key,
            "direction": direction,
            "target": target,
            "within_days": int(expected.get("within_days", 7)),
        }
    raise _refuse("no_expected_outcome", "the decision forecasts no KPI it can be judged by")


def _refs(d: OptimizationDecision) -> list[str]:
    kept = [r for r in d.data_refs if campaigns.REF.match(r)]
    out = list(dict.fromkeys([f"ad_campaign:{d.ad_campaign_id}", *kept]))
    return out[:MAX_DATA_REFS]


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    decision_id: UUID,
    *,
    now: datetime | None = None,
) -> tuple[OptimizationDecision, AdDecision]:
    """Ask the gateway for an optimization decision's change, as the optimization engine.
    The decision becomes ``requested`` with its action request, or ``rejected`` when the
    gateway refuses it; audited."""
    now = now or datetime.now(UTC)
    d = await get_decision(session, brand_id, decision_id)
    await session.refresh(d, with_for_update=True)
    if d.status != "proposed":
        raise _refuse("already_decided", f"this decision is already {d.status}")
    if d.kind != "change" or d.chosen not in KINDS:
        raise _refuse("nothing_to_do", "only a pause or a budget change is asked for")
    if d.gate.get("passed") is not True:
        raise _refuse("gate_not_passed", "its sufficiency gate did not pass")
    if now - d.evaluated_at > MAX_AGE:
        raise _refuse("decision_stale", "it was evaluated more than 24 hours ago: evaluate again")
    newest = await session.scalar(
        select(OptimizationDecision.id)
        .where(OptimizationDecision.ad_campaign_id == d.ad_campaign_id)
        .order_by(OptimizationDecision.evaluated_at.desc(), OptimizationDecision.id.desc())
        .limit(1)
    )
    if newest != d.id:
        raise _refuse("decision_superseded", "a newer decision on the campaign exists")
    again = replay(d)
    if again is None or (again.kind, again.chosen) != (d.kind, d.chosen):
        raise _refuse("not_reproducible", "its stored inputs no longer give the same choice")
    c = await session.get(AdCampaign, d.ad_campaign_id, with_for_update=True)
    if c is None or c.brand_id != brand_id:
        raise ProblemError(404, "not_found", "ad campaign not found")
    kind = KINDS[str(d.chosen)]
    budget = None
    if kind == "budget_change":
        multiplier = next(x["multiplier"] for x in d.candidates if x["name"] == d.chosen)
        budget = new_budget(c.budget_minor, str(multiplier))
        if budget <= 0:
            raise _refuse("budget_unknown", "the new budget would not be positive")
    ad = await ad_decisions.request_as_agent(
        session,
        ctx,
        c,
        kind=kind,
        budget_minor=budget,
        rationale=f"Optimization decision {d.id}: {d.rationale}"[:2000],
        data_refs=_refs(d),
        expected_outcome=expected_of(d),
        source={
            "kind": "optimization_decision",
            "optimization_decision_id": str(d.id),
            "gate_passed": d.gate.get("passed") is True,
            "chosen": d.chosen,
        },
    )
    d.action_request_id = ad.action_request_id
    d.status = "rejected" if ad.status == "rejected" else "requested"
    await session.flush()
    await audit.record(
        session,
        ctx,
        REQUESTED,
        "optimization_decision",
        d.id,
        {
            "ad_campaign_id": str(c.id),
            "ad_decision_id": str(ad.id),
            "action_request_id": str(ad.action_request_id) if ad.action_request_id else None,
            "chosen": d.chosen,
            "status": d.status,
        },
    )
    return d, ad
