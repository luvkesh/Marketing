"""Analysing a started experiment and reviewing its conclusion (backlog 8.1.3).

``analyse`` reads each arm's posts from ``measurement`` and stores an
``experiment_analysis`` with one ``experiment_result`` per arm. An arm's posts are the
publications of its adaptation that the platform confirmed (published and verified); a
post's numbers are its newest snapshot from the account's measurement source, in the
experiment's data realm. A share KPI sums each post's successes and trials; any other KPI
is the registry's value per post (``measurement.service.evaluate``). A post without every
input the KPI needs makes its arm ``unavailable`` with the reason: missing is never zero.

The statistics and the proposed conclusion are pure code (``mos.experiments.analysis``).
The analysis is ``experimental`` when every counted post was published while the
experiment ran and within its planned days, on the same channels in every arm; otherwise
``observational`` (correlation only), with the reason.

A reviewer accepts or rejects the newest proposed analysis (``approvals.decide``): never
the experiment's creator (CLAUDE.md constraint 12; 403 ``creator_cannot_review``).
Accepting ``winner``, ``no_difference`` or ``stopped_early`` concludes the experiment; an
``inconclusive`` analysis cannot be accepted. A newer analysis supersedes a proposed one.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.experiments import analysis, design, service
from mos.experiments.models import (
    Experiment,
    ExperimentAnalysis,
    ExperimentArm,
    ExperimentResult,
)
from mos.integrations.models import IntegrationAccount
from mos.measurement import posts as post_numbers
from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.service import evaluate
from mos.publishing.models import Publication


@dataclass(frozen=True)
class _Post:
    publication: Publication
    observations: list[MetricObservation]
    source: DataSource | None
    reason: str | None


@dataclass(frozen=True)
class Read:
    data: analysis.ArmData
    observation_ids: list[str]
    posts: list[Publication]


def _dec(value: float | None, places: int = 6) -> Decimal | None:
    return None if value is None else round(Decimal(repr(value)), places)


async def _posts(session: AsyncSession, row: Experiment, arm: ExperimentArm) -> list[_Post]:
    pubs = list(
        await session.scalars(
            select(Publication)
            .where(
                Publication.brand_id == row.brand_id,
                Publication.adaptation_id == arm.adaptation_id,
                Publication.status == "published",
                Publication.external_id.is_not(None),
                Publication.verified_at.is_not(None),
            )
            .order_by(Publication.published_at, Publication.id)
        )
    )
    out = []
    for pub in pubs:
        account = (
            await session.get(IntegrationAccount, pub.integration_account_id)
            if pub.integration_account_id is not None
            else None
        )
        source = (
            await session.get(DataSource, account.data_source_id)
            if account is not None and account.data_source_id is not None
            else None
        )
        if source is None or source.brand_id != row.brand_id:
            out.append(_Post(pub, [], None, "its account reports no post numbers"))
            continue
        assert pub.external_id is not None  # noqa: S101 (filtered above)
        rows = await post_numbers.newest_snapshot(session, row.brand_id, source, pub.external_id)
        rows = [o for o in rows if o.data_realm == row.data_realm]
        reason = None if rows else "no numbers have been read for it yet"
        out.append(_Post(pub, rows, source, reason))
    return out


def _read_arm(
    row: Experiment, kpi: KpiDefinition, arm: ExperimentArm, posts: list[_Post], today: date
) -> Read:
    comparison = design.comparison_of(kpi)
    pubs = [p.publication for p in posts]
    if not posts:
        data = analysis.ArmData(
            arm.id, arm.is_control, 0, reason=f"arm {arm.name} has no verified published post"
        )
        return Read(data, [], pubs)
    blocked = [p for p in posts if p.reason is not None]
    if blocked:
        why = f"a post of arm {arm.name} has no numbers: {blocked[0].reason}"
        return Read(analysis.ArmData(arm.id, arm.is_control, len(posts), reason=why), [], pubs)
    used: list[str] = []
    if comparison.test == "two_proportions":
        totals = {comparison.successes: 0, comparison.trials: 0}
        for p in posts:
            by_key = {o.metric_key: o for o in p.observations}
            for key in totals:
                o = by_key.get(key or "")
                if o is None or o.value_status != "present" or o.value is None:
                    why = f"a post of arm {arm.name} has no {key} reported"
                    data = analysis.ArmData(arm.id, arm.is_control, len(posts), reason=why)
                    return Read(data, [], pubs)
                totals[key] += int(o.value)
                used.append(str(o.id))
        s, n = totals[comparison.successes], totals[comparison.trials]
        if n == 0:
            why = f"arm {arm.name} has no {comparison.trials} yet"
            return Read(analysis.ArmData(arm.id, arm.is_control, len(posts), reason=why), [], pubs)
        data = analysis.ArmData(arm.id, arm.is_control, len(posts), successes=s, trials=n)
        return Read(data, used, pubs)
    values: list[Decimal] = []
    for p in posts:
        assert p.source is not None  # noqa: S101 (no reason, so a source)
        value, ids, _ = evaluate(kpi, [(o, p.source) for o in p.observations], today)
        if value.status != "ok" or value.value is None:
            why = f"a post of arm {arm.name} has no {kpi.key}: {value.reason}"
            data = analysis.ArmData(arm.id, arm.is_control, len(posts), reason=why)
            return Read(data, [], pubs)
        values.append(Decimal(value.value))
        used.extend(str(i) for i in ids)
    data = analysis.ArmData(arm.id, arm.is_control, len(posts), values=tuple(values))
    return Read(data, used, pubs)


def _classify(row: Experiment, reads: list[Read]) -> tuple[str, str | None]:
    started = row.started_at
    assert started is not None  # noqa: S101 (a started experiment)
    for r in reads:
        for p in r.posts:
            when = p.published_at or p.verified_at
            if when is None or when < started:
                return "observational", "a post counted was published before the experiment"
            if when.date() > row.planned_end:
                return "observational", "a post counted was published after the planned end"
    channels = [{p.channel for p in r.posts} for r in reads if r.posts]
    if channels and any(c != channels[0] for c in channels):
        return "observational", "the arms' posts are on different channels"
    return "experimental", None


async def analyse(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    experiment_id: UUID,
    *,
    today: date | None = None,
) -> ExperimentAnalysis:
    """Analyse a started experiment now (see the module docstring). 409 ``not_started``
    for a draft, ``concluded`` once concluded."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person asks for an analysis")
    locked = await service.locked_design(session, brand_id, experiment_id)
    row = locked.experiment
    if row.status == "concluded":
        raise ProblemError(409, "concluded", "the experiment is concluded")
    kpi = registry().get(row.kpi_key, row.kpi_version)
    if kpi is None:  # pragma: no cover (registry versions never disappear)
        raise ProblemError(409, "unknown_kpi", f"{row.kpi_key}@{row.kpi_version} is gone")
    today = today or datetime.now(UTC).date()
    reads = [
        _read_arm(row, kpi, arm, await _posts(session, row, arm), today) for arm in locked.arms
    ]
    found = analysis.analyse(
        analysis.Design(
            test=row.test,  # type: ignore[arg-type]
            alpha=float(row.alpha),
            required_per_arm=row.required_sample_per_arm,
            higher_is_better=kpi.direction == "higher_is_better",
            boundaries=row.boundaries,
            stopped=row.status == "stopped",
        ),
        [r.data for r in reads],
    )
    classification, why = _classify(row, reads)
    for old in await session.scalars(
        select(ExperimentAnalysis)
        .where(ExperimentAnalysis.experiment_id == row.id, ExperimentAnalysis.status == "proposed")
        .with_for_update()
    ):
        old.status = "superseded"
    made = ExperimentAnalysis(
        organization_id=ctx.org_id,
        brand_id=row.brand_id,
        experiment_id=row.id,
        design_hash=row.design_hash,
        method=found.method,
        as_of=today,
        information=Decimal(str(round(found.information, 6))),
        look=found.look,
        sample_reached=found.sample_reached,
        conclusion=found.conclusion,
        winner_arm_id=found.winner_arm_id,
        reason=found.reason,
        classification=classification,
        classification_reason=why,
        status="proposed",
        requested_by=ctx.user_id,
        data_realm=row.data_realm,
    )
    session.add(made)
    await session.flush()
    for r, read in zip(found.results, reads, strict=True):
        session.add(
            ExperimentResult(
                organization_id=ctx.org_id,
                brand_id=row.brand_id,
                analysis_id=made.id,
                arm_id=r.arm_id,
                is_control=r.is_control,
                posts=r.posts,
                sample=r.sample,
                successes=r.successes,
                value=_dec(r.value),
                sd=_dec(r.sd),
                status=r.status,
                reason=r.reason,
                sample_reached=r.sample_reached,
                effect=_dec(r.effect),
                ci_low=_dec(r.ci_low),
                ci_high=_dec(r.ci_high),
                confidence=_dec(r.confidence),
                statistic=_dec(r.statistic),
                p_value=_dec(r.p_value, 10),
                p_adjusted=_dec(r.p_adjusted, 10),
                probability_beats_control=_dec(r.probability_beats_control, 10),
                method=r.method,
                observation_ids=read.observation_ids if r.status == "ok" else [],
            )
        )
    await session.flush()
    await audit.record(
        session,
        ctx,
        "experiment.analysed",
        "experiment_analysis",
        made.id,
        {
            "experiment_id": str(row.id),
            "conclusion": made.conclusion,
            "classification": classification,
            "sample_reached": made.sample_reached,
            "information": str(made.information),
            "method": made.method,
        },
    )
    return made


async def analyses(
    session: AsyncSession, brand_id: UUID, experiment_id: UUID
) -> list[ExperimentAnalysis]:
    await service.get(session, brand_id, experiment_id)
    return list(
        await session.scalars(
            select(ExperimentAnalysis)
            .where(ExperimentAnalysis.experiment_id == experiment_id)
            .order_by(ExperimentAnalysis.created_at.desc(), ExperimentAnalysis.id.desc())
        )
    )


async def one(
    session: AsyncSession, brand_id: UUID, experiment_id: UUID, analysis_id: UUID
) -> ExperimentAnalysis:
    row = await session.get(ExperimentAnalysis, analysis_id)
    if row is None or row.brand_id != brand_id or row.experiment_id != experiment_id:
        raise not_found("analysis")
    return row


async def results_of(session: AsyncSession, analysis_id: UUID) -> list[ExperimentResult]:
    return list(
        await session.scalars(
            select(ExperimentResult)
            .where(ExperimentResult.analysis_id == analysis_id)
            .order_by(ExperimentResult.is_control.desc(), ExperimentResult.id)
        )
    )


async def review(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    experiment_id: UUID,
    analysis_id: UUID,
    decision: Literal["accept", "reject"],
    note: str | None,
) -> ExperimentAnalysis:
    """A reviewer who is not the experiment's creator accepts or rejects the newest
    proposed analysis. 409 ``not_proposed`` for one already reviewed or superseded,
    ``nothing_to_accept`` for an inconclusive one."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person reviews a conclusion")
    experiment = await session.get(Experiment, experiment_id, with_for_update=True)
    if experiment is None or experiment.brand_id != brand_id:
        raise not_found("experiment")
    row = await one(session, brand_id, experiment_id, analysis_id)
    if experiment.created_by == ctx.user_id:
        raise ProblemError(
            403, "creator_cannot_review", "you designed this experiment: someone else reviews it"
        )
    if row.status != "proposed":
        raise ProblemError(409, "not_proposed", f"this analysis is {row.status}")
    note = (note or "").strip() or None
    if decision == "reject" and note is None:
        raise ProblemError(422, "validation_failed", "a rejection needs a reason")
    if decision == "accept":
        if row.conclusion == "inconclusive":
            raise ProblemError(
                409, "nothing_to_accept", "an inconclusive analysis concludes nothing"
            )
        if row.design_hash != experiment.design_hash:  # pragma: no cover (the trigger)
            raise ProblemError(409, "design_changed", "the design differs from the analysis")
    row.status = "accepted" if decision == "accept" else "rejected"
    row.reviewed_by = ctx.user_id
    row.reviewed_at = datetime.now(UTC)
    row.review_note = note
    if decision == "accept":
        experiment.status = "concluded"
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"experiment.analysis_{row.status}",
        "experiment_analysis",
        row.id,
        {
            "experiment_id": str(experiment.id),
            "conclusion": row.conclusion,
            "classification": row.classification,
            "experiment_status": experiment.status,
        },
    )
    return row
