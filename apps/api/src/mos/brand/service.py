"""Versioned company profile, guideline sections (confirmed vs AI-proposed) and claims."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.brand.models import (
    GUIDELINE_SECTIONS,
    ApprovedClaim,
    CompanyProfileVersion,
    GuidelineSectionVersion,
)
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7


async def _lock_brand(session: AsyncSession, brand_id: UUID) -> None:
    """Serialize version writes per brand (versions are numbered max+1)."""
    row = (
        await session.execute(
            text("SELECT id FROM brand WHERE id = :b FOR UPDATE"), {"b": brand_id}
        )
    ).first()
    if row is None:
        raise not_found("brand")


# --- company profile ---------------------------------------------------------------------


async def current_profile(session: AsyncSession, brand_id: UUID) -> CompanyProfileVersion | None:
    return await session.scalar(
        select(CompanyProfileVersion).where(
            CompanyProfileVersion.brand_id == brand_id, CompanyProfileVersion.is_current
        )
    )


async def save_profile(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, content: dict[str, Any]
) -> CompanyProfileVersion:
    await _lock_brand(session, brand_id)
    previous = await current_profile(session, brand_id)
    if previous is not None and previous.content == content:
        return previous  # no-op: identical content does not create a version
    if previous is not None:
        previous.is_current = False
        await session.flush()
    row = CompanyProfileVersion(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        version=(previous.version + 1) if previous else 1,
        is_current=True,
        content=content,
        created_by_type=ctx.actor_type,
        created_by_id=ctx.actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "company_profile.versioned",
        "company_profile_version",
        row.id,
        {
            "brand_id": str(brand_id),
            "version": row.version,
            "changed": sorted(diff(previous.content if previous else {}, content)),
        },
    )
    return row


async def profile_versions(session: AsyncSession, brand_id: UUID) -> list[CompanyProfileVersion]:
    return list(
        (
            await session.scalars(
                select(CompanyProfileVersion)
                .where(CompanyProfileVersion.brand_id == brand_id)
                .order_by(CompanyProfileVersion.version.desc())
            )
        ).all()
    )


async def profile_version(
    session: AsyncSession, brand_id: UUID, version: int
) -> CompanyProfileVersion:
    row = await session.scalar(
        select(CompanyProfileVersion).where(
            CompanyProfileVersion.brand_id == brand_id, CompanyProfileVersion.version == version
        )
    )
    if row is None:
        raise not_found("profile version")
    return row


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    keys = set(before) | set(after)
    return {
        k: {"before": before.get(k), "after": after.get(k)}
        for k in sorted(keys)
        if before.get(k) != after.get(k)
    }


# --- guideline sections --------------------------------------------------------------------


def _check_section(section: str) -> None:
    if section not in GUIDELINE_SECTIONS:
        raise ProblemError(404, "not_found", f"unknown guideline section '{section}'")


async def _next_version(session: AsyncSession, brand_id: UUID, section: str) -> int:
    current = await session.scalar(
        select(func.max(GuidelineSectionVersion.version)).where(
            GuidelineSectionVersion.brand_id == brand_id,
            GuidelineSectionVersion.section == section,
        )
    )
    return (current or 0) + 1


async def _retire_confirmed(session: AsyncSession, brand_id: UUID, section: str) -> None:
    await session.execute(
        update(GuidelineSectionVersion)
        .where(
            GuidelineSectionVersion.brand_id == brand_id,
            GuidelineSectionVersion.section == section,
            GuidelineSectionVersion.is_current,
        )
        .values(is_current=False)
    )


def _require_human(ctx: OrgContext) -> None:
    if ctx.actor_type != "user":
        raise ProblemError(
            403, "human_confirmation_required", "only a person can confirm brand knowledge"
        )


async def confirm_section(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, section: str, content: dict[str, Any]
) -> GuidelineSectionVersion:
    _check_section(section)
    _require_human(ctx)
    await _lock_brand(session, brand_id)
    await _retire_confirmed(session, brand_id, section)
    now = datetime.now(UTC)
    row = GuidelineSectionVersion(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        section=section,
        version=await _next_version(session, brand_id, section),
        status="confirmed",
        is_current=True,
        content=content,
        rationale=None,
        source_refs=[],
        created_by_type=ctx.actor_type,
        created_by_id=ctx.actor_id,
        created_at=now,
        decided_by=ctx.actor_id,
        decided_at=now,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "guideline.confirmed",
        "guideline_section_version",
        row.id,
        {"brand_id": str(brand_id), "section": section, "version": row.version},
    )
    return row


async def propose_section(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    section: str,
    content: dict[str, Any],
    *,
    rationale: str,
    source_refs: list[str],
) -> GuidelineSectionVersion:
    """Used by agents (P2/P3) and humans alike. Never becomes confirmed by itself."""
    _check_section(section)
    await _lock_brand(session, brand_id)
    row = GuidelineSectionVersion(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        section=section,
        version=await _next_version(session, brand_id, section),
        status="ai_proposed",
        is_current=False,
        content=content,
        rationale=rationale,
        source_refs=source_refs,
        created_by_type=ctx.actor_type,
        created_by_id=ctx.actor_id,
        created_at=datetime.now(UTC),
        decided_by=None,
        decided_at=None,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "guideline.proposed",
        "guideline_section_version",
        row.id,
        {"brand_id": str(brand_id), "section": section, "version": row.version},
    )
    return row


async def decide_proposal(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, proposal_id: UUID, *, accept: bool
) -> GuidelineSectionVersion:
    _require_human(ctx)
    await _lock_brand(session, brand_id)
    row = await session.get(GuidelineSectionVersion, proposal_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("proposal")
    if row.status != "ai_proposed":
        raise ProblemError(409, "already_decided", f"proposal is {row.status}")
    if accept:
        await _retire_confirmed(session, brand_id, row.section)
        row.status, row.is_current = "confirmed", True
    else:
        row.status = "rejected"
    row.decided_by, row.decided_at = ctx.actor_id, datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"guideline.proposal_{'accepted' if accept else 'rejected'}",
        "guideline_section_version",
        row.id,
        {"section": row.section, "version": row.version},
    )
    return row


async def guidelines_overview(
    session: AsyncSession, brand_id: UUID
) -> tuple[list[GuidelineSectionVersion], list[GuidelineSectionVersion]]:
    confirmed = (
        await session.scalars(
            select(GuidelineSectionVersion)
            .where(
                GuidelineSectionVersion.brand_id == brand_id,
                GuidelineSectionVersion.is_current,
                GuidelineSectionVersion.status == "confirmed",
            )
            .order_by(GuidelineSectionVersion.section)
        )
    ).all()
    pending = (
        await session.scalars(
            select(GuidelineSectionVersion)
            .where(
                GuidelineSectionVersion.brand_id == brand_id,
                GuidelineSectionVersion.status == "ai_proposed",
            )
            .order_by(GuidelineSectionVersion.created_at)
        )
    ).all()
    return list(confirmed), list(pending)


async def section_history(
    session: AsyncSession, brand_id: UUID, section: str
) -> list[GuidelineSectionVersion]:
    _check_section(section)
    return list(
        (
            await session.scalars(
                select(GuidelineSectionVersion)
                .where(
                    GuidelineSectionVersion.brand_id == brand_id,
                    GuidelineSectionVersion.section == section,
                )
                .order_by(GuidelineSectionVersion.version.desc())
            )
        ).all()
    )


# --- claims ----------------------------------------------------------------------------------

_CLAIM_TRANSITIONS = {
    "submit": ({"draft", "rejected"}, "pending_approval"),
    "approve": ({"pending_approval"}, "approved"),
    "reject": ({"pending_approval"}, "rejected"),
    "retire": ({"approved"}, "retired"),
}


async def get_claim(session: AsyncSession, brand_id: UUID, claim_id: UUID) -> ApprovedClaim:
    claim = await session.get(ApprovedClaim, claim_id, with_for_update=True)
    if claim is None or claim.brand_id != brand_id:
        raise not_found("claim")
    return claim


async def create_claim(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, fields: dict[str, Any]
) -> ApprovedClaim:
    claim = ApprovedClaim(organization_id=ctx.org_id, brand_id=brand_id, status="draft", **fields)
    session.add(claim)
    await session.flush()
    await audit.record(
        session, ctx, "claim.created", "approved_claim", claim.id, {"brand_id": str(brand_id)}
    )
    return claim


async def update_claim(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, claim_id: UUID, fields: dict[str, Any]
) -> ApprovedClaim:
    claim = await get_claim(session, brand_id, claim_id)
    if claim.status not in ("draft", "rejected"):
        raise ProblemError(409, "claim_locked", f"a {claim.status} claim cannot be edited")
    for key, value in fields.items():
        setattr(claim, key, value)
    await session.flush()
    await audit.record(
        session, ctx, "claim.updated", "approved_claim", claim.id, {"fields": sorted(fields)}
    )
    return claim


async def transition_claim(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    claim_id: UUID,
    action: str,
    note: str | None = None,
) -> ApprovedClaim:
    claim = await get_claim(session, brand_id, claim_id)
    allowed_from, target = _CLAIM_TRANSITIONS[action]
    if claim.status not in allowed_from:
        raise ProblemError(409, "invalid_transition", f"cannot {action} a {claim.status} claim")
    if action in ("approve", "reject"):
        _require_human(ctx)
        if action == "approve" and not claim.evidence and not claim.no_evidence_acknowledged:
            raise ProblemError(
                422,
                "evidence_required",
                "add supporting evidence or explicitly acknowledge that none exists",
            )
        claim.decided_by, claim.decided_at, claim.decision_note = (
            ctx.user_id,
            datetime.now(UTC),
            note,
        )
    claim.status = target
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"claim.{action}",
        "approved_claim",
        claim.id,
        {"status": target, "note": note},
    )
    return claim
