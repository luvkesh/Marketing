"""What an optimization decision led to (backlog 8.2.3, P8 exit criterion 3).

An optimization decision that was asked for (``mos.optimization.actions``, 8.4.1) is carried
out as an ``ad_decision`` the optimization engine requested, linked by its action request.
That ad decision's outcome is observed by ``mos.ads.outcomes`` (the AdOutcomes workflow)
once its days are over and settled; ``follow`` then copies it onto the optimization
decision, which becomes ``evaluated``. Nothing is measured here: the numbers are the ad
decision's, from measurement, with their classification.

The copy has the ad decision's keys (``kpi_key``, ``kpi_version``, ``direction``, ``after``,
``before``, ``change_percent``, ``met``, ``classification``, ``reason``, ``data_realm``,
``evaluated_on``, as ``mos.learnings`` reads a ``decision_outcome``) plus
``ad_decision_id``, the ad decision's ``expected`` outcome and ``source: "ad_decision"``.

Missing is not zero, and never negative: an outcome whose ``met`` is not a boolean, or whose
classification is ``unavailable``, is copied as ``classification: "unavailable"`` with
``met`` null and the reason. Only a measured, judged miss counts as a verified negative
outcome; the demotion trigger for two of them in a row of one autonomous action type
already counts the engine's ad decisions (``mos.ads.outcomes._second_miss``: the engine asks
as an agent, so its requests are autonomous when the gateway allowed them), so nothing is
counted twice here.
"""

from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import AdDecision
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.optimization.models import OptimizationDecision
from mos.outbox import service as outbox

EVALUATED: Final = "optimization.decision.evaluated"
# Asked for, and perhaps seen run: its ad decision may be judged.
WAITING: Final = ("requested", "executed")
# Most decisions followed in one run; the next run takes the rest.
PER_RUN: Final = 200
COPIED: Final = (
    "kpi_key",
    "kpi_version",
    "direction",
    "after",
    "before",
    "change_percent",
    "met",
    "classification",
    "reason",
    "data_realm",
    "evaluated_on",
)


def observed_of(ad: AdDecision) -> dict[str, Any]:
    """The optimization decision's observed outcome from its ad decision's."""
    o = ad.observed_outcome or {}
    out: dict[str, Any] = {k: o.get(k) for k in COPIED}
    known = isinstance(o.get("met"), bool) and o.get("classification") not in (
        None,
        "unavailable",
    )
    if not known:
        out["met"] = None
        out["change_percent"] = None
        out["classification"] = "unavailable"
        out["reason"] = o.get("reason") or "the ad decision's outcome has no value"
    out["ad_decision_id"] = str(ad.id)
    out["expected"] = dict(ad.expected_outcome)
    out["source"] = "ad_decision"
    return out


async def follow(session: AsyncSession, ctx: OrgContext) -> int:
    """Copy each evaluated ad decision's outcome onto the optimization decision it carried
    out, which becomes ``evaluated``; audited and on the event stream. Returns how many."""
    rows = (
        await session.execute(
            select(OptimizationDecision, AdDecision)
            .join(
                AdDecision,
                (AdDecision.action_request_id == OptimizationDecision.action_request_id)
                & (AdDecision.ad_campaign_id == OptimizationDecision.ad_campaign_id),
            )
            .where(
                OptimizationDecision.status.in_(WAITING),
                OptimizationDecision.action_request_id.is_not(None),
                AdDecision.status == "evaluated",
                AdDecision.observed_outcome.is_not(None),
            )
            .order_by(OptimizationDecision.evaluated_at, OptimizationDecision.id)
            .limit(PER_RUN)
            .with_for_update(of=OptimizationDecision, skip_locked=True)
        )
    ).all()
    for d, ad in rows:
        observed = observed_of(ad)
        d.observed_outcome, d.status = observed, "evaluated"
        await session.flush()
        body = {
            "ad_campaign_id": str(d.ad_campaign_id),
            "ad_decision_id": str(ad.id),
            "chosen": d.chosen,
            "kpi_key": observed["kpi_key"],
            "met": observed["met"],
            "change_percent": observed["change_percent"],
            "classification": observed["classification"],
        }
        await audit.record(session, ctx, EVALUATED, "optimization_decision", d.id, body)
        await outbox.emit(
            session, ctx, EVALUATED, "optimization_decision", d.id, body, brand_id=d.brand_id
        )
    return len(rows)
