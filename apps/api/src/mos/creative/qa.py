"""QA reviews (backlog 4.4.1): the deterministic checks run on one version of a brief or of
master content, recorded with every check's result.

A brief is reviewed when it is sent for review (stage ``brief``) and master content when it
is sent to QA (stage ``draft``); either can be reviewed again, for example after the
prohibited terms change. Approving needs the version's newest review to have passed. Later
stages (``final`` after the AI review, ``pre_publish``) come with the AI review (4.4.2) and
publishing (P5).
"""

from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.brand.service import brand_rules
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.creative import checks, claims
from mos.creative.models import ContentBrief, MasterContent, QaReview
from mos.planning.calendar import local_of
from mos.planning.models import CalendarEntry

STAGE_OF: Final = {"content_brief": "brief", "master_content": "draft"}
_SUBJECT_COLUMN: Final = {
    "content_brief": "content_brief_id",
    "master_content": "master_content_id",
}


def _texts(subject: ContentBrief | MasterContent) -> list[tuple[str, str]]:
    if isinstance(subject, ContentBrief):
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
) -> ContentBrief | MasterContent:
    subject: ContentBrief | MasterContent | None = (
        await session.get(ContentBrief, subject_id)
        if subject_type == "content_brief"
        else await session.get(MasterContent, subject_id)
    )
    if subject is None or subject.brand_id != brand_id:
        raise not_found(subject_type.replace("_", " "))
    return subject


async def material(session: AsyncSession, subject: ContentBrief | MasterContent) -> checks.Material:
    entry = await session.get(CalendarEntry, subject.calendar_entry_id)
    if entry is None:
        raise not_found("calendar entry")
    allowed: frozenset[UUID] | None = None
    if isinstance(subject, MasterContent):
        brief = await session.get(ContentBrief, subject.brief_id)
        allowed = frozenset(brief.claim_ids) if brief else frozenset()
    named = list(subject.claim_ids)
    rows = await claims.by_id(session, set(named))
    _, banned = await brand_rules(session, subject.brand_id)
    return checks.Material(
        subject_type="content_brief" if isinstance(subject, ContentBrief) else "master_content",
        texts=_texts(subject),
        claim_ids=named,
        claim_texts={c.id: c.claim_text for c in rows.values() if c.brand_id == subject.brand_id},
        unusable=await claims.unusable(
            session,
            subject.brand_id,
            named,
            planned_day=local_of(entry).date(),
            today=await claims.today(session, subject.brand_id),
        ),
        allowed_claim_ids=allowed,
        banned_terms=banned,
    )


async def review(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    subject_type: str,
    subject_id: UUID,
) -> QaReview:
    """Runs the checks on the version as it is now and records the result."""
    subject = await _subject(session, brand_id, subject_type, subject_id)
    result = checks.run(await material(session, subject))
    row = QaReview(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        subject_type=subject_type,
        stage=STAGE_OF[subject_type],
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


async def passed(session: AsyncSession, subject_type: str, subject_id: UUID) -> bool:
    """Whether the version's newest QA review passed."""
    column = getattr(QaReview, _SUBJECT_COLUMN[subject_type])
    outcome = await session.scalar(
        select(QaReview.outcome)
        .where(column == subject_id)
        .order_by(QaReview.created_at.desc(), QaReview.id.desc())
        .limit(1)
    )
    return outcome == "passed"
