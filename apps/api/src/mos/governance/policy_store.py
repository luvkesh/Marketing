"""Stored policy rule sets (policy.py): one current version per organization. Only people
with ``governance.manage`` and access to every brand change them, never agents."""

from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, forbidden, not_found
from mos.governance import policy
from mos.governance.models import PolicySet


async def current(session: AsyncSession) -> PolicySet | None:
    return await session.scalar(select(PolicySet).where(PolicySet.superseded_at.is_(None)))


async def history(session: AsyncSession) -> list[PolicySet]:
    return list(await session.scalars(select(PolicySet).order_by(PolicySet.version.desc())))


async def version(session: AsyncSession, number: int) -> PolicySet | None:
    return await session.scalar(select(PolicySet).where(PolicySet.version == number))


def label(row: PolicySet) -> str:
    """How a decision names the rules it saw (``action_request.policy_version``)."""
    return f"v{row.version}"


async def outcome_for(session: AsyncSession, subject: policy.Subject) -> policy.Outcome:
    row = await current(session)
    if row is None:
        return policy.NO_POLICY
    return policy.evaluate(policy.RuleSet.model_validate(row.rules), label(row), subject)


def can_change(ctx: OrgContext) -> bool:
    """People with ``governance.manage`` and access to every brand; never agents."""
    return (
        ctx.actor_type == "user"
        and ctx.user_id is not None
        and "governance.manage" in ctx.permissions
        and ctx.brand_ids is None
    )


def _require_change(ctx: OrgContext) -> None:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people change governance settings")
    if "governance.manage" not in ctx.permissions:
        raise forbidden("governance.manage")
    if ctx.brand_ids is not None:
        raise ProblemError(
            403,
            "forbidden",
            "policy applies to every brand; brand-limited members cannot change it",
        )


async def restore(
    session: AsyncSession,
    ctx: OrgContext,
    number: int,
    expected_version: int,
    note: str | None = None,
) -> tuple[PolicySet, bool]:
    """Make an earlier version's rules current again, as a new version (history is never
    rewritten). Like any change it is made from the version the person saw
    (``expected_version``); restoring what is already current changes nothing."""
    _require_change(ctx)
    row = await version(session, number)
    if row is None:
        raise not_found("policy version")
    try:
        rules = policy.RuleSet.model_validate(row.rules)
    except ValidationError:
        # Rules saved under an older rule format: restoring them must not guess.
        raise ProblemError(
            409,
            "policy_version_unreadable",
            f"version {number} uses a rule format this version of the product cannot read",
        ) from None
    return await save(
        session,
        ctx,
        rules,
        note or f"Restored version {number}",
        expected_version,
        restored_from=number,
    )


async def save(
    session: AsyncSession,
    ctx: OrgContext,
    rules: policy.RuleSet,
    note: str | None = None,
    expected_version: int | None = None,
    restored_from: int | None = None,
) -> tuple[PolicySet, bool]:
    """Make ``rules`` the current version. The same rules as the current version return it
    unchanged (False); anything else adds a version (True).

    ``expected_version`` is the version the change was made from (0 for none yet). An editor
    sends the whole rule set, so saving over a version someone else added since would drop
    their change silently: that is refused with ``concurrent_change``. Saving the current
    rules again never conflicts, so a repeated submit is harmless."""
    _require_change(ctx)
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"policy:{ctx.org_id}"},
    )
    body = rules.model_dump(mode="json")
    previous = await current(session)
    if previous is not None and previous.rules == body:
        return previous, False
    current_version = previous.version if previous is not None else 0
    if expected_version is not None and expected_version != current_version:
        raise ProblemError(
            409,
            "concurrent_change",
            f"the rules changed since version {expected_version}; reload and edit again",
            detail={"current_version": current_version},
        )
    latest = await session.scalar(select(func.max(PolicySet.version)))
    if previous is not None:
        previous.superseded_at = datetime.now(UTC)
        await session.flush()
    row = PolicySet(
        organization_id=ctx.org_id,
        version=(latest or 0) + 1,
        rules=body,
        note=note,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "governance.policy.changed",
        "policy_set",
        row.id,
        {
            "version": row.version,
            "previous": previous.version if previous else None,
            "enforced": [r.id for r in rules.rules if r.mode == "enforce"],
            "dry_run": [r.id for r in rules.rules if r.mode == "dry_run"],
            **({"restored_from": restored_from} if restored_from is not None else {}),
        },
    )
    return row, True
