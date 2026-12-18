"""Hero posts (backlog 7.3.2): which verified posts did so much better than the brand's
usual posts that they are worth more reach, and why.

``hero_score@1`` is computed in code from stored inputs only, so a stored score is
computed again from its row (``score(row.inputs)``). Its components, each 0 to 100 with a
fixed weight:

- performance (45): the post's percentile of engagement rate by impressions against its
  baseline (``mos.measurement.baselines``, 7.3.1);
- clicks (15): its percentile of click-through rate against the same baseline, the
  commercial intent the platforms report (people clicking through to the brand's pages);
- conversions (10): first-party conversions from the post. Not measured yet (orders and
  conversions come with backlog 7.6), so always missing for now;
- automatic checks (10): the newest deterministic QA run of the post's adaptation passed
  (100) or failed (0);
- brand review (10): the newest AI brand review (QA stage ``final``) passed or failed;
- asset quality (10): the share of the asset checks (usable, licensed, readable text,
  logo) that passed in that newest QA run; missing for a post with no images or video.

Missing is never zero: a missing component is left out and the score is the weighted mean
of the components that have a value, with ``coverage`` the share of the weights they hold.
Without performance there is no score (unavailable, with its reason). A post is a hero
candidate when its engagement rate is at least two usual spreads above the median (robust
z-score 2 or more) and its automatic checks did not fail.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.creative.models import ChannelAdaptation, QaReview
from mos.integrations.models import IntegrationAccount
from mos.measurement import baselines
from mos.measurement.values import MetricValue
from mos.publishing.models import HeroScore, Publication

SCORER = "hero_score@1"
PERFORMANCE_KPI = "er_impressions"
CLICKS_KPI = "ctr"
# Two usual spreads (robust z-score) above the brand's median.
CANDIDATE_Z = Decimal(2)
ASSET_CHECKS = ("assets_usable", "licences_valid", "text_contrast", "logo_present")
NO_CONVERSIONS = (
    "Sales and sign-ups from a post are not measured yet: first-party conversions come "
    "with orders and attribution (backlog 7.6)."
)


@dataclass(frozen=True)
class Component:
    key: str
    weight: int
    label: str
    # The statistics or platform term behind it, for a tooltip.
    term: str


COMPONENTS: tuple[Component, ...] = (
    Component(
        "performance",
        45,
        "Engagement against your usual posts",
        "Percentile of engagement rate by impressions (er_impressions@1) against the "
        "post's baseline (post_baseline@1: same channel and format, last 90 days)",
    ),
    Component(
        "clicks",
        15,
        "People clicking through",
        "Percentile of click-through rate (ctr@1) against the same baseline",
    ),
    Component(
        "conversions",
        10,
        "Sales or sign-ups it brought",
        "First-party conversions attributed to the post (backlog 7.6)",
    ),
    Component(
        "qa",
        10,
        "Passed the automatic checks",
        "Newest deterministic QA run of the adaptation (outcome passed)",
    ),
    Component(
        "brand_review",
        10,
        "Passed the brand review",
        "Newest AI brand review of the adaptation (QA stage final, outcome passed)",
    ),
    Component(
        "asset_quality",
        10,
        "Image and video quality",
        "Share of asset checks passed: " + ", ".join(ASSET_CHECKS),
    ),
)


@dataclass(frozen=True)
class Scored:
    score: MetricValue
    coverage: int
    candidate: bool
    components: list[dict[str, Any]]


def _dec(v: object) -> Decimal | None:
    return Decimal(str(v)) if v is not None else None


def _component_value(key: str, inputs: Mapping[str, Any]) -> tuple[Decimal | None, str | None]:
    part = inputs.get(key) or {}
    if key in ("performance", "clicks"):
        pct = part.get("percentile") or {}
        value = _dec(pct.get("value"))
        return value, None if value is not None else str(pct.get("reason") or "Not measured.")
    if key == "conversions":
        return None, NO_CONVERSIONS
    if key in ("qa", "brand_review"):
        outcome = part.get("outcome")
        if outcome is None:
            return None, str(part.get("reason") or "Not run.")
        return Decimal(100 if outcome == "passed" else 0), None
    ran, passed = part.get("ran"), part.get("passed")
    if not ran:
        return None, str(part.get("reason") or "No asset checks ran.")
    return Decimal(str(passed)) * 100 / Decimal(str(ran)), None


def score(inputs: Mapping[str, Any]) -> Scored:
    """``hero_score@1`` from its stored inputs alone (deterministic, no model)."""
    components: list[dict[str, Any]] = []
    total = Decimal(0)
    weights = 0
    for c in COMPONENTS:
        value, reason = _component_value(c.key, inputs)
        if value is not None:
            total += value * c.weight
            weights += c.weight
        components.append(
            {
                "key": c.key,
                "weight": c.weight,
                "status": "ok" if value is not None else "unavailable",
                "value": None if value is None else str(value.quantize(Decimal("0.1"))),
                "reason": reason,
            }
        )
    performance = components[0]
    z = _dec(((inputs.get("performance") or {}).get("robust_z") or {}).get("value"))
    qa_failed = (inputs.get("qa") or {}).get("outcome") == "failed"
    common: dict[str, Any] = {
        "kpi": "hero_score",
        "version": 1,
        "unit": "score",
        "inputs": {c["key"]: c["value"] for c in components},
        "context": {"scorer": SCORER},
        "data_realm": inputs.get("data_realm"),
    }
    if performance["status"] != "ok":
        missing = MetricValue(
            status="unavailable",
            value=None,
            classification="unavailable",
            reason=performance["reason"],
            **common,
        )
        return Scored(missing, weights, False, components)
    mean = (total / weights).quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN)
    scored = MetricValue(
        status="ok",
        value=str(mean),
        classification="calculated",
        notes=[f"{100 - weights}% of the weight had no value and is left out"]
        if weights < 100
        else [],
        **common,
    )
    candidate = z is not None and z >= CANDIDATE_Z and not qa_failed
    return Scored(scored, weights, candidate, components)


def _qa_inputs(reviews: list[QaReview], adaptation: ChannelAdaptation | None) -> dict[str, Any]:
    """The adaptation's newest deterministic QA run and newest AI brand review."""
    checks = next((r for r in reviews if r.stage != "final"), None)
    review = next((r for r in reviews if r.stage == "final"), None)
    out: dict[str, Any] = {
        "qa": {"outcome": checks.outcome, "qa_review_id": str(checks.id)}
        if checks
        else {"outcome": None, "reason": "No automatic checks ran on this post's content."},
        "brand_review": {"outcome": review.outcome, "qa_review_id": str(review.id)}
        if review
        else {"outcome": None, "reason": "No AI brand review ran on this post's content."},
    }
    if adaptation is not None and not adaptation.asset_version_ids:
        out["asset_quality"] = {"reason": "The post has no images or video."}
    elif checks is None:
        out["asset_quality"] = {"reason": "No asset checks ran on this post's content."}
    else:
        ran = [c for c in checks.checks if c.get("check") in ASSET_CHECKS]
        out["asset_quality"] = {
            "ran": len(ran),
            "passed": sum(1 for c in ran if c.get("outcome") == "passed"),
            "qa_review_id": str(checks.id),
        }
    return out


def _standing_inputs(s: baselines.Standing | None, reason: str) -> dict[str, Any]:
    if s is None:
        return {"percentile": {"value": None, "reason": reason}}
    return {
        "value": s.value.model_dump(mode="json"),
        "percentile": s.percentile.model_dump(mode="json"),
        "robust_z": s.robust_z.model_dump(mode="json"),
    }


async def refresh(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, today: date
) -> list[HeroScore]:
    """Scores every verified post of the brand published in the baseline's window, as of
    today, and stores each with its inputs (one row per post and day, replaced when scored
    again that day). Audited once, with the counts."""
    rows = list(
        await session.execute(
            select(Publication, IntegrationAccount.data_source_id)
            .join(IntegrationAccount, IntegrationAccount.id == Publication.integration_account_id)
            .where(
                Publication.brand_id == brand_id,
                Publication.status == "published",
                Publication.verified_at.is_not(None),
                Publication.external_id.is_not(None),
                IntegrationAccount.data_source_id.is_not(None),
            )
            .order_by(Publication.published_at, Publication.id)
        )
    )
    posts = [
        baselines.BaselinePost(
            str(p.id),
            source_id or UUID(int=0),
            p.external_id or "",
            p.channel,
            p.format,
            (p.published_at or p.verified_at or datetime.now(UTC)).astimezone(UTC).date(),
        )
        for p, source_id in rows
    ]
    ranked = {
        s.key: s
        for s in await baselines.standings(
            session, brand_id, posts, today=today, kpis=(PERFORMANCE_KPI, CLICKS_KPI)
        )
    }
    by_id = {str(p.id): p for p, _ in rows}
    adaptation_ids = sorted({p.adaptation_id for p, _ in rows})
    adaptations = {
        a.id: a
        for a in await session.scalars(
            select(ChannelAdaptation).where(ChannelAdaptation.id.in_(adaptation_ids))
        )
    }
    reviews: dict[UUID, list[QaReview]] = {}
    for r in await session.scalars(
        select(QaReview)
        .where(QaReview.channel_adaptation_id.in_(adaptation_ids))
        .order_by(QaReview.created_at.desc(), QaReview.id.desc())
    ):
        reviews.setdefault(r.channel_adaptation_id or r.id, []).append(r)
    stored: list[HeroScore] = []
    for key, standing in ranked.items():
        pub = by_id[key]
        found = standing.standings
        reason = standing.reason or "This post's numbers are not read yet."
        inputs: dict[str, Any] = {
            "scorer": SCORER,
            "as_of": today.isoformat(),
            "data_realm": standing.group.data_realm if standing.group else pub.data_realm,
            "numbers_as_of": standing.as_of.isoformat() if standing.as_of else None,
            "performance": _standing_inputs(found.get(PERFORMANCE_KPI), reason),
            "clicks": _standing_inputs(found.get(CLICKS_KPI), reason),
            "conversions": {"reason": NO_CONVERSIONS},
            **_qa_inputs(reviews.get(pub.adaptation_id, []), adaptations.get(pub.adaptation_id)),
        }
        result = score(inputs)
        values = {
            "organization_id": ctx.org_id,
            "brand_id": brand_id,
            "publication_id": pub.id,
            "scorer": SCORER,
            "as_of": today,
            "status": result.score.status,
            "score": _dec(result.score.value),
            "coverage": result.coverage,
            "candidate": result.candidate,
            "reason": result.score.reason,
            "inputs": inputs,
            "components": result.components,
            "data_realm": inputs["data_realm"],
            "computed_by": ctx.user_id,
        }
        statement = insert(HeroScore).values(**values)
        upsert = statement.on_conflict_do_update(
            index_elements=["publication_id", "scorer", "as_of"],
            set_={
                k: statement.excluded[k]
                for k in values
                if k not in ("publication_id", "scorer", "as_of")
            }
            | {"computed_at": datetime.now(UTC)},
        ).returning(HeroScore)
        row = (await session.scalars(upsert, execution_options={"populate_existing": True})).one()
        stored.append(row)
    await audit.record(
        session,
        ctx,
        "publishing.hero_scores.refreshed",
        "brand",
        brand_id,
        {
            "scorer": SCORER,
            "as_of": today.isoformat(),
            "scored": sum(1 for r in stored if r.status == "ok"),
            "unavailable": sum(1 for r in stored if r.status != "ok"),
            "candidates": sum(1 for r in stored if r.candidate),
        },
    )
    return stored


async def latest(
    session: AsyncSession, brand_id: UUID, *, candidates_only: bool = False
) -> list[tuple[HeroScore, Publication]]:
    """Each post's newest stored score (hero candidates first, then by score)."""
    newest = (
        select(HeroScore.publication_id, func.max(HeroScore.as_of).label("as_of"))
        .where(HeroScore.brand_id == brand_id, HeroScore.scorer == SCORER)
        .group_by(HeroScore.publication_id)
        .subquery()
    )
    query = (
        select(HeroScore, Publication)
        .join(
            newest,
            (newest.c.publication_id == HeroScore.publication_id)
            & (newest.c.as_of == HeroScore.as_of),
        )
        .join(Publication, Publication.id == HeroScore.publication_id)
        .where(HeroScore.brand_id == brand_id, HeroScore.scorer == SCORER)
    )
    if candidates_only:
        query = query.where(HeroScore.candidate.is_(True))
    rows = [(h, p) for h, p in await session.execute(query)]
    return sorted(
        rows,
        key=lambda r: (not r[0].candidate, -(r[0].score or Decimal(-1)), str(r[0].publication_id)),
    )


CHANNEL_NAMES = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "linkedin": "LinkedIn",
    "x": "X",
    "youtube": "YouTube",
}


def _usual(channel: str, fmt: str) -> str:
    """ "your usual Instagram posts", "your usual LinkedIn video posts"."""
    name = CHANNEL_NAMES.get(channel, channel)
    return f"your usual {name} posts" if fmt == "post" else f"your usual {name} {fmt} posts"


@dataclass(frozen=True)
class Reason:
    text: str
    # The platform or statistics term behind it, for a tooltip.
    term: str


def why(row: HeroScore, channel: str, fmt: str) -> list[Reason]:
    """Why the post is (or is not) a hero candidate, in plain words, from its stored
    inputs."""
    inputs = row.inputs
    perf = inputs.get("performance") or {}
    pct = (perf.get("percentile") or {}).get("value")
    z = _dec((perf.get("robust_z") or {}).get("value"))
    out: list[Reason] = []
    if pct is None:
        reason = (perf.get("percentile") or {}).get("reason") or "Not measured yet."
        out.append(Reason("Not enough posts yet to compare it with", str(reason)))
    else:
        mine = (perf.get("value") or {}).get("value")
        usual = (perf.get("percentile") or {}).get("inputs", {}).get("median")
        posts = (perf.get("percentile") or {}).get("inputs", {}).get("posts")
        term = (
            f"Engagement rate by impressions {mine}% against a median of {usual}% over "
            f"{posts} {channel} {fmt} posts in 90 days; percentile {pct}"
            + (f", robust z-score {z}" if z is not None else "")
        )
        if z is not None and z >= CANDIDATE_Z:
            text = f"Doing much better than {_usual(channel, fmt)}"
        elif z is not None and z <= -CANDIDATE_Z:
            text = f"Doing much worse than {_usual(channel, fmt)}"
        else:
            text = f"Doing about as well as {_usual(channel, fmt)}"
        out.append(Reason(text, term))
    clicks = ((inputs.get("clicks") or {}).get("percentile") or {}).get("value")
    if clicks is not None and Decimal(str(clicks)) >= 75:
        out.append(
            Reason(
                "More people clicked through than on most of your posts",
                f"Click-through rate percentile {clicks}",
            )
        )
    qa = (inputs.get("qa") or {}).get("outcome")
    if qa == "passed":
        out.append(Reason("Passed the automatic checks", "Newest QA run passed"))
    elif qa == "failed":
        out.append(Reason("Failed the automatic checks", "Newest QA run failed"))
    review = (inputs.get("brand_review") or {}).get("outcome")
    if review is not None:
        text = "Passed the brand review" if review == "passed" else "Failed the brand review"
        out.append(Reason(text, f"Newest AI brand review: {review}"))
    out.append(Reason("Sales from it are not measured yet", NO_CONVERSIONS))
    return out
