"""Versioned company profile, guideline sections (confirmed vs AI-proposed) and claims."""

import json
import re
from datetime import UTC, datetime
from typing import Any, Final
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
from mos.iam import service as iam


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


def check_version(current: int | None, expected: int | None, what: str) -> None:
    """Refuse (409 ``version_conflict``) a save made from a form that was loaded when
    another version was current (``expected`` 0: none existed yet), so a later save
    never silently undoes someone else's. ``expected`` None skips the check."""
    if expected is not None and (current or 0) != expected:
        raise ProblemError(
            409,
            "version_conflict",
            f"someone changed the {what} while you were editing; reload to see their changes",
        )


async def save_profile(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    content: dict[str, Any],
    *,
    expected_version: int | None = None,
    what: str = "company profile",
) -> CompanyProfileVersion:
    await _lock_brand(session, brand_id)
    previous = await current_profile(session, brand_id)
    check_version(previous.version if previous else None, expected_version, what)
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
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    section: str,
    content: dict[str, Any],
    *,
    expected_version: int | None = None,
) -> GuidelineSectionVersion:
    _check_section(section)
    _require_human(ctx)
    await _lock_brand(session, brand_id)
    current = await session.scalar(
        select(GuidelineSectionVersion).where(
            GuidelineSectionVersion.brand_id == brand_id,
            GuidelineSectionVersion.section == section,
            GuidelineSectionVersion.is_current,
            GuidelineSectionVersion.status == "confirmed",
        )
    )
    check_version(current.version if current else None, expected_version, "guideline")
    if current is not None and current.content == content:
        # Confirming the same words again changes nothing: no new version.
        return current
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


def _check_period(valid_from: Any, valid_to: Any) -> None:
    """A statement cannot stop applying before it starts."""
    if valid_from is not None and valid_to is not None and valid_to < valid_from:
        raise ProblemError(
            422, "invalid_period", "the statement's last valid day is before its first"
        )


async def create_claim(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, fields: dict[str, Any]
) -> ApprovedClaim:
    _check_period(fields.get("valid_from"), fields.get("valid_to"))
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
    _check_period(
        fields.get("valid_from", claim.valid_from), fields.get("valid_to", claim.valid_to)
    )
    for key, value in fields.items():
        setattr(claim, key, value)
    await session.flush()
    await audit.record(
        session, ctx, "claim.updated", "approved_claim", claim.id, {"fields": sorted(fields)}
    )
    return claim


# What makes a person a statement's writer: they made it, changed it or sent it for approval.
_CLAIM_WRITING = ("claim.created", "claim.updated", "claim.submit")


# The permission that approves statements.
_APPROVE_CLAIMS = "claims.approve"


async def _nobody_else_approves(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> bool:
    """Whether no other active member who can see the brand may approve statements."""
    return ctx.user_id is not None and not await iam.someone_else_holds(
        session, ctx.org_id, brand_id, _APPROVE_CLAIMS, besides=ctx.user_id
    )


async def _check_own_claim(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    claim_id: UUID,
    action: str,
    *,
    self_approve: bool,
) -> bool:
    """Creator is not the final reviewer (CLAUDE.md rule 12), with ADR-030's one-person
    exception as for posts and action requests: a writer may approve their own statement
    only when no other active member who can see the brand may approve statements, and only
    with the tick (``self_approve``). Rejecting one's own stays with someone else. Who wrote
    it is read from the audit log, which records every create, edit and send. True when the
    decision is a self-approval (to be recorded as one). Agents never reach here
    (``_require_human``)."""
    if ctx.user_id is None:
        return False
    writers = await audit.people_who(session, "approved_claim", claim_id, _CLAIM_WRITING)
    if ctx.user_id not in writers:
        return False
    alone = await _nobody_else_approves(session, ctx, brand_id)
    if action != "approve" or not self_approve:
        raise ProblemError(
            403,
            "creator_cannot_approve",
            "the person who wrote or sent this statement cannot approve or reject it",
            {"only_approver": alone},
        )
    if not alone:
        raise ProblemError(
            403,
            "other_approver_exists",
            "someone else on the team can approve this, so they decide it",
        )
    return True


async def claim_decisions(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, claims: list[ApprovedClaim]
) -> dict[UUID, tuple[bool, bool, bool]]:
    """For each statement: whether the signed-in person may approve or reject it (a person,
    not an agent or the app, who holds ``claims.approve`` and did not write, change or send
    it), whether they may approve it as their own under ADR-030 (alone, with the tick), and
    whether it was self-approved (decided by one of its writers, which only the exception
    allows; derived, not stored). The same rules ``transition_claim`` enforces, so a page can
    leave out buttons that would fail."""
    writers = await audit.people_who_each(
        session, "approved_claim", [c.id for c in claims], _CLAIM_WRITING
    )
    person = (
        ctx.actor_type == "user" and ctx.user_id is not None and _APPROVE_CLAIMS in ctx.permissions
    )
    alone = person and await _nobody_else_approves(session, ctx, brand_id)
    out: dict[UUID, tuple[bool, bool, bool]] = {}
    for c in claims:
        wrote = writers.get(c.id, set())
        own = ctx.user_id in wrote
        decided = c.status in ("approved", "retired") and c.decided_by is not None
        self_approved = decided and c.decided_by in wrote
        out[c.id] = (
            person and not own,
            alone and own and c.status == "pending_approval",
            self_approved,
        )
    return out


async def transition_claim(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    claim_id: UUID,
    action: str,
    note: str | None = None,
    *,
    self_approve: bool = False,
) -> ApprovedClaim:
    claim = await get_claim(session, brand_id, claim_id)
    allowed_from, target = _CLAIM_TRANSITIONS[action]
    if claim.status not in allowed_from:
        raise ProblemError(409, "invalid_transition", f"cannot {action} a {claim.status} claim")
    if (
        action in ("submit", "approve")
        and not claim.evidence
        and not claim.no_evidence_acknowledged
    ):
        # Checked when it is sent too: a statement waiting for approval cannot be edited, so
        # one sent without evidence could only be rejected to be fixed.
        raise ProblemError(
            422,
            "evidence_required",
            "add supporting evidence or explicitly acknowledge that none exists",
        )
    if action in ("approve", "reject"):
        _require_human(ctx)
        own = await _check_own_claim(
            session, ctx, brand_id, claim.id, action, self_approve=self_approve
        )
        claim.decided_by, claim.decided_at, claim.decision_note = (
            ctx.user_id,
            datetime.now(UTC),
            note,
        )
    else:
        own = False
    claim.status = target
    await session.flush()
    data: dict[str, Any] = {"status": target, "note": note}
    if own:
        data["self_approved"] = True
    await audit.record(session, ctx, f"claim.{action}", "approved_claim", claim.id, data)
    return claim


# --- rules for reviewers (Brand Guardian, QA checks) ---------------------------------------

# Parts of the prohibited terminology section with more words than this are rules, not terms.
MAX_TERM_WORDS: Final = 4


def _section_text(content: dict[str, Any]) -> str:
    text = content.get("text")
    return text if isinstance(text, str) and len(content) == 1 else json.dumps(content)


async def brand_rules(session: AsyncSession, brand_id: UUID) -> tuple[list[str], list[str]]:
    """Confirmed sections as ``section: text``, and the terms of the prohibited
    terminology section (the Brand Guardian's input; the monthly plan uses it too)."""
    confirmed, _ = await guidelines_overview(session, brand_id)
    guidelines = [f"{s.section}: {_section_text(s.content)}" for s in confirmed][:100]
    banned = [
        term
        for section in confirmed
        if section.section == "prohibited_terminology"
        for term in prohibited_terms(_section_text(section.content))
    ]
    return guidelines, banned[:200]


def prohibited_terms(text: str) -> list[str]:
    """Lines or comma-separated parts, without bullets or quotes; longer parts are rules
    (left to the guidelines), not terms."""
    terms = []
    for part in re.split(r"[\n,;]+", text):
        term = part.strip().lstrip("-*\u2022").strip().strip("\"'\u201c\u201d")
        if term and len(term.split()) <= MAX_TERM_WORDS:
            terms.append(term)
    return terms
