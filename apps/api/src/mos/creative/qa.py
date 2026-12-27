"""QA reviews (backlog 4.4.1): the deterministic checks run on one version of a brief, of
master content or of a channel adaptation, recorded with every check's result.

A brief is reviewed when it is sent for review (stage ``brief``), master content and
adaptations when they are sent to QA (stage ``draft``); any can be reviewed again, for
example after the prohibited terms change.

The AI review (backlog 4.4.2, stage ``final``) comes after: the Brand Guardian reads master
content or an adaptation whose newest deterministic review passed, and never one whose did
not (``ai_request`` refuses, so the reviewer is not asked). ``record_ai`` keeps its verdict
from the agent's own stored run, issues placed on the field they quote. Approving needs the
version's newest deterministic review passed and, once it has one, its newest AI review
passed too. The ``ContentProduction`` workflow (4.1.4) runs the reviewer and turns failures
into revisions. ``pre_publish`` comes with publishing (P5).
"""

from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import BrandReview, BrandReviewRequest
from mos.agents.hybrid import normal
from mos.agents.models import AgentExecution
from mos.audit import service as audit
from mos.brand.service import brand_rules
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import brand_card, checks, claims, formats, licences, media
from mos.creative.models import (
    OPEN_QA_TEAM_RUN,
    AssetVersion,
    ChannelAdaptation,
    ContentBrief,
    MasterContent,
    QaReview,
    QaTeamRun,
)
from mos.planning.calendar import local_of
from mos.planning.models import CalendarEntry

AI_STAGE: Final = "final"
AI_SUBJECTS: Final = ("master_content", "channel_adaptation")
REVIEW_CONTRACT: Final = "brand_guardian.review@1"
STAGE_OF: Final = {
    "content_brief": "brief",
    "master_content": "draft",
    "channel_adaptation": "draft",
}
_SUBJECT_COLUMN: Final = {
    "content_brief": "content_brief_id",
    "master_content": "master_content_id",
    "channel_adaptation": "channel_adaptation_id",
}
_MODEL: Final[dict[str, type[ContentBrief | MasterContent | ChannelAdaptation]]] = {
    "content_brief": ContentBrief,
    "master_content": MasterContent,
    "channel_adaptation": ChannelAdaptation,
}
Subject = ContentBrief | MasterContent | ChannelAdaptation


def _texts(subject: Subject) -> list[tuple[str, str]]:
    if isinstance(subject, ChannelAdaptation):
        pairs = media.copy_texts(subject.copy)
    elif isinstance(subject, ContentBrief):
        pairs = [("topic", subject.topic)]
        pairs += [(f"key_messages[{i}]", m) for i, m in enumerate(subject.key_messages)]
        pairs += [("cta", subject.cta or ""), ("notes", subject.notes or "")]
    else:
        pairs = [
            ("concept", subject.concept),
            ("headline", subject.headline),
            ("core_message", subject.core_message),
            ("body", subject.body),
            ("cta", subject.cta or ""),
        ]
    return [(name, text) for name, text in pairs if text]


async def _subject(
    session: AsyncSession, brand_id: UUID, subject_type: str, subject_id: UUID
) -> Subject:
    subject: Subject | None = None
    if subject_type == "content_brief":
        subject = await session.get(ContentBrief, subject_id)
    elif subject_type == "master_content":
        subject = await session.get(MasterContent, subject_id)
    elif subject_type == "channel_adaptation":
        subject = await session.get(ChannelAdaptation, subject_id)
    if subject is None or subject.brand_id != brand_id:
        raise not_found(subject_type.replace("_", " "))
    return subject


def _type_of(subject: Subject) -> str:
    return next(name for name, model in _MODEL.items() if isinstance(subject, model))


async def _renders(
    session: AsyncSession, brand_id: UUID, asset_version_ids: list[UUID]
) -> tuple[list[checks.RenderFacts], list[tuple[str, str]]]:
    """The rendered images among the versions shown, and the texts drawn on them."""
    rows = await session.scalars(
        select(AssetVersion).where(
            AssetVersion.id.in_(asset_version_ids),
            AssetVersion.brand_id == brand_id,
            AssetVersion.origin == "rendered",
        )
    )
    by_id = {v.id: v.generation or {} for v in rows}
    facts: list[checks.RenderFacts] = []
    texts: list[tuple[str, str]] = []
    for i, version_id in enumerate(asset_version_ids):
        if version_id not in by_id:
            continue
        made = by_id[version_id]
        found = [(str(f["slot"]), str(f["rule"])) for f in made.get("findings", [])]
        facts.append(checks.RenderFacts(i, found, bool(made.get("logo"))))
        texts += [(f"asset_version_ids[{i}].{k}", str(v)) for k, v in made.get("texts", {}).items()]
    return facts, texts


async def material(session: AsyncSession, subject: Subject) -> checks.Material:
    entry = await session.get(CalendarEntry, subject.calendar_entry_id)
    if entry is None:
        raise not_found("calendar entry")
    planned_day = local_of(entry).date()
    today = await claims.today(session, subject.brand_id)
    allowed: frozenset[UUID] | None = None
    limits: formats.FormatLimits | None = None
    shown: list[formats.Media] = []
    unusable: list[int] = []
    licensed: list[licences.Shown] = []
    rendered: list[checks.RenderFacts] = []
    drawn: list[tuple[str, str]] = []
    copy: dict[str, Any] = {}
    mode: str | None = None
    master_texts: list[str] = []
    if isinstance(subject, ChannelAdaptation):
        # An adaptation carries its master content's claims, which the brief allowed.
        master = await session.get(MasterContent, subject.master_content_id)
        named = list(master.claim_ids) if master else []
        mode = subject.mode
        if master is not None:
            master_texts = [
                t for t in (master.headline, master.core_message, master.body, master.cta) if t
            ]
        shown, unusable = await media.load(session, subject.brand_id, subject.asset_version_ids)
        # It goes out on the planned day, or as soon as approved once that has passed.
        licensed = await licences.shown(
            session, subject.brand_id, subject.asset_version_ids, max(planned_day, today)
        )
        limits = formats.limits(subject.channel, subject.format)
        copy = subject.copy
        rendered, drawn = await _renders(session, subject.brand_id, list(subject.asset_version_ids))
    else:
        named = list(subject.claim_ids)
    if isinstance(subject, MasterContent):
        brief = await session.get(ContentBrief, subject.brief_id)
        allowed = frozenset(brief.claim_ids) if brief else frozenset()
    rows = await claims.by_id(session, set(named))
    own = [c for c in rows.values() if c.brand_id == subject.brand_id]
    _, banned = await brand_rules(session, subject.brand_id)
    return checks.Material(
        subject_type=_type_of(subject),
        texts=_texts(subject) + drawn,
        claim_ids=named,
        claim_texts={c.id: c.claim_text for c in own},
        unusable=await claims.unusable(
            session, subject.brand_id, named, planned_day=planned_day, today=today
        ),
        allowed_claim_ids=allowed,
        banned_terms=banned,
        format_limits=limits,
        copy=copy,
        media=shown,
        unusable_assets=unusable,
        licences=licensed,
        disclosures={c.id: c.disclosure for c in own if c.disclosure},
        renders=rendered,
        mode=mode,
        master_texts=master_texts,
        tier=await brand_card.tier_of(session, subject.brand_id),
    )


async def review(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    subject_type: str,
    subject_id: UUID,
    *,
    pre_publish: bool = False,
    rerun: bool = False,
) -> QaReview:
    """Runs the checks on the version as it is now and records the result. ``pre_publish``
    records it as the check made when an adaptation is about to go out (backlog 5.3.2).
    ``rerun`` (the QA team checking again) keeps the version's newest review when the checks
    found exactly the same, so asking again does not pile up copies of one result."""
    if pre_publish and subject_type != "channel_adaptation":
        raise ValueError("only channel adaptations are published")
    subject = await _subject(session, brand_id, subject_type, subject_id)
    result = checks.run(await material(session, subject))
    if rerun and not pre_publish:
        column = getattr(QaReview, _SUBJECT_COLUMN[subject_type])
        newest = await session.scalar(
            select(QaReview)
            .where(QaReview.brand_id == brand_id, column == subject.id, QaReview.stage != AI_STAGE)
            .order_by(QaReview.created_at.desc(), QaReview.id.desc())
            .limit(1)
        )
        if (
            newest is not None
            and newest.stage == STAGE_OF[subject_type]
            and newest.checks == result.checks
            and sorted(newest.check_versions) == result.registry
        ):
            return newest
    row = QaReview(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        subject_type=subject_type,
        stage="pre_publish" if pre_publish else STAGE_OF[subject_type],
        outcome="passed" if result.passed else "failed",
        checks=result.checks,
        check_versions=result.registry,
        requested_by_type=ctx.actor_type if ctx.actor_type in ("user", "agent") else "system",
        requested_by_id=ctx.actor_id,
        **{_SUBJECT_COLUMN[subject_type]: subject.id},
    )
    session.add(row)
    await session.flush()
    failed = [c["check"] for c in result.checks if c["outcome"] == "failed"]
    await audit.record(
        session,
        ctx,
        f"qa_review.{row.outcome}",
        "qa_review",
        row.id,
        {
            "brand_id": str(brand_id),
            "subject_type": subject_type,
            "subject_id": str(subject.id),
            "version": subject.version,
            "stage": row.stage,
            "failed_checks": failed,
        },
    )
    return row


async def reviews(
    session: AsyncSession, brand_id: UUID, subject_type: str, subject_id: UUID
) -> list[QaReview]:
    """Newest first."""
    column = getattr(QaReview, _SUBJECT_COLUMN[subject_type])
    rows = await session.scalars(
        select(QaReview)
        .where(QaReview.brand_id == brand_id, column == subject_id)
        .order_by(QaReview.created_at.desc(), QaReview.id.desc())
    )
    return list(rows)


@dataclass(frozen=True)
class AssetReview:
    """A QA review of an adaptation version that shows an asset version, and where."""

    review: QaReview
    adaptation: ChannelAdaptation
    position: int


HISTORY_LIMIT: Final = 200


async def asset_history(
    session: AsyncSession, brand_id: UUID, version_id: UUID
) -> list[AssetReview]:
    """An asset version's QA history: the reviews of every adaptation version that shows
    it, newest first, with its position among the adaptation's media."""
    version = await session.get(AssetVersion, version_id)
    if version is None or version.brand_id != brand_id:
        raise not_found("asset version")
    rows = await session.execute(
        select(QaReview, ChannelAdaptation)
        .join(ChannelAdaptation, QaReview.channel_adaptation_id == ChannelAdaptation.id)
        .where(
            QaReview.brand_id == brand_id,
            ChannelAdaptation.brand_id == brand_id,
            ChannelAdaptation.asset_version_ids.contains([version_id]),
        )
        .order_by(QaReview.created_at.desc(), QaReview.id.desc())
        .limit(HISTORY_LIMIT)
    )
    return [
        AssetReview(review, adaptation, list(adaptation.asset_version_ids).index(version_id))
        for review, adaptation in rows
    ]


async def _newest(
    session: AsyncSession, subject_type: str, subject_id: UUID, *, ai: bool
) -> str | None:
    """The outcome of the version's newest AI review, or of its newest deterministic one."""
    column = getattr(QaReview, _SUBJECT_COLUMN[subject_type])
    stage = QaReview.stage == AI_STAGE if ai else QaReview.stage != AI_STAGE
    outcome: str | None = await session.scalar(
        select(QaReview.outcome)
        .where(column == subject_id, stage)
        .order_by(QaReview.created_at.desc(), QaReview.id.desc())
        .limit(1)
    )
    return outcome


async def ai_outcomes(session: AsyncSession, subject_type: str, subject_id: UUID) -> dict[str, str]:
    """The outcome of the version's newest AI review by each reviewing agent (the QA team:
    the Brand Guardian, the content critic), by agent id."""
    column = getattr(QaReview, _SUBJECT_COLUMN[subject_type])
    rows = await session.execute(
        select(AgentExecution.agent_id, QaReview.outcome)
        .join(AgentExecution, AgentExecution.id == QaReview.agent_execution_id)
        .where(column == subject_id, QaReview.stage == AI_STAGE)
        .order_by(QaReview.created_at.desc(), QaReview.id.desc())
    )
    newest: dict[str, str] = {}
    for agent_id, outcome in rows:
        newest.setdefault(agent_id, outcome)
    return newest


# Why a version may not be approved yet, in words for the person deciding.
CHECKS_NOT_PASSED: Final = "This version has not passed its QA checks."
TEAM_READING: Final = "The QA team is still reading this version: approve it once they are done."
NOT_REVIEWED: Final = (
    "Not every QA reviewer has a verdict on this version yet: ask the QA team to read it"
    " before approving."
)
REVIEW_FAILED: Final = "A QA reviewer did not pass this version: see its review."


async def not_passed_reason(
    session: AsyncSession, subject_type: str, subject_id: UUID
) -> str | None:
    """Why the version may not be approved yet, or ``None`` when it may: its newest
    deterministic review passed and, for master content and adaptations, no QA team run is
    still reading it and every reviewer the team has now (the Brand Guardian, the content
    critic) has a newest AI review that passed. A reviewer still to read it, or one that
    could not (skipped: escalated, invalid output), is not a pass."""
    from mos.creative import qa_team

    if await _newest(session, subject_type, subject_id, ai=False) != "passed":
        return CHECKS_NOT_PASSED
    if subject_type not in AI_SUBJECTS:
        return None
    reading = await session.scalar(
        select(QaTeamRun.id)
        .where(QaTeamRun.version_id == subject_id, QaTeamRun.status.in_(OPEN_QA_TEAM_RUN))
        .limit(1)
    )
    if reading is not None:
        return TEAM_READING
    outcomes = await ai_outcomes(session, subject_type, subject_id)
    if any(outcome != "passed" for outcome in outcomes.values()):
        return REVIEW_FAILED
    if any(agent not in outcomes for agent in qa_team.team()):
        return NOT_REVIEWED
    return None


async def approvable(session: AsyncSession, subject_type: str, subject_id: UUID) -> bool:
    """Whether a person may approve the waiting version now (see ``not_passed_reason``)."""
    return await not_passed_reason(session, subject_type, subject_id) is None


async def passed(session: AsyncSession, subject_type: str, subject_id: UUID) -> bool:
    """Whether nothing has failed: the version's newest deterministic review passed and, for
    every agent that has reviewed it, that agent's newest AI review too. The production
    workflows use it between reviewers, and publishing on versions already approved;
    deciding on a waiting version needs ``approvable``."""
    if await _newest(session, subject_type, subject_id, ai=False) != "passed":
        return False
    outcomes = await ai_outcomes(session, subject_type, subject_id)
    return all(outcome == "passed" for outcome in outcomes.values())


async def require_checks_passed(session: AsyncSession, subject_type: str, subject_id: UUID) -> None:
    if subject_type not in AI_SUBJECTS:
        raise ProblemError(422, "no_ai_review", "only master content and adaptations get one")
    if await _newest(session, subject_type, subject_id, ai=False) != "passed":
        raise ProblemError(
            409, "checks_not_passed", "the QA checks have not passed for this version"
        )


async def ai_request(
    session: AsyncSession, brand_id: UUID, subject_type: str, subject_id: UUID
) -> BrandReviewRequest:
    """What the Brand Guardian reads for the version: its text by field, the channel format
    (adaptations), the confirmed guidelines, the usable claims it names with their required
    disclosures, and the prohibited terms. Refused unless its QA checks passed."""
    subject = await _subject(session, brand_id, subject_type, subject_id)
    await require_checks_passed(session, subject_type, subject.id)
    m = await material(session, subject)
    guidelines, banned = await brand_rules(session, brand_id)
    card = await brand_card.load(session, brand_id)
    if card.text is not None:
        # The brand card leads, so the review judges position, personality and audience fit.
        guidelines = [f"brand_style: {card.text}", *guidelines][:100]
    refused = {u.claim_id for u in m.unusable}
    claims_used = [
        m.claim_texts[c]
        + (f" (required disclosure: {m.disclosures[c]})" if c in m.disclosures else "")
        for c in m.claim_ids
        if c in m.claim_texts and c not in refused
    ]
    channel = None
    if isinstance(subject, ChannelAdaptation):
        channel = f"{subject.channel} {subject.format}"
    return BrandReviewRequest(
        content="\n\n".join(f"{name}: {text}" for name, text in m.texts)[:20_000] or "(no text)",
        channel=channel,
        guidelines=guidelines,
        approved_claims=claims_used[:200],
        banned_terms=banned,
    )


def _field_of(quoted: str, texts: list[tuple[str, str]]) -> str:
    """The field whose text holds the quoted excerpt, else ``content``."""
    needle = " ".join(normal(quoted).casefold().split())
    for name, value in texts:
        if needle and needle in " ".join(normal(value).casefold().split()):
            return name
    return "content"


async def record_ai(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    subject_type: str,
    subject_id: UUID,
    execution_id: UUID,
) -> QaReview:
    """Keeps the Brand Guardian's review of the version, read from its stored run; the same
    run again finds the review it made."""
    existing = await session.scalar(
        select(QaReview).where(QaReview.agent_execution_id == execution_id)
    )
    if existing is not None:
        return existing
    subject = await _subject(session, brand_id, subject_type, subject_id)
    run = await session.get(AgentExecution, execution_id)
    if run is None or run.brand_id != brand_id:
        raise not_found("agent execution")
    if run.status != "succeeded" or run.output_contract != REVIEW_CONTRACT or run.output is None:
        raise ProblemError(422, "not_a_review", "the run gave no brand review")
    await require_checks_passed(session, subject_type, subject.id)
    review = BrandReview.model_validate(run.output)
    texts = _texts(subject)
    outcome = "passed" if review.verdict == "pass" else "failed"
    check = {
        "check": run.agent_id,
        "version": run.agent_version,
        "outcome": outcome,
        "verdict": review.verdict,
        "confidence": review.confidence,
        "findings": [
            {
                "field": _field_of(issue.excerpt, texts),
                "rule": issue.rule,
                "excerpt": issue.excerpt,
                "severity": issue.severity,
                "suggestion": issue.suggestion,
            }
            for issue in review.issues
        ],
    }
    row = QaReview(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        subject_type=subject_type,
        stage=AI_STAGE,
        outcome=outcome,
        checks=[check],
        check_versions=[f"{run.agent_id}@{run.agent_version}"],
        requested_by_type="agent",
        requested_by_id=run.id,
        agent_execution_id=run.id,
        **{_SUBJECT_COLUMN[subject_type]: subject.id},
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"qa_review.{outcome}",
        "qa_review",
        row.id,
        {
            "brand_id": str(brand_id),
            "subject_type": subject_type,
            "subject_id": str(subject.id),
            "version": subject.version,
            "stage": AI_STAGE,
            "verdict": review.verdict,
            "agent_execution_id": str(run.id),
        },
    )
    return row
