"""Stored policy rule sets (policy.py): one current version per organization. Only people
with ``governance.manage`` and access to every brand change them, never agents."""

from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, forbidden
from mos.governance import policy
from mos.governance.models import PolicySet


async def current(session: AsyncSession) -> PolicySet | None:
    return await session.scalar(select(PolicySet).where(PolicySet.superseded_at.is_(None)))


async def history(session: AsyncSession) -> list[PolicySet]:
    return list(await session.scalars(select(PolicySet).order_by(PolicySet.version.desc())))


def label(row: PolicySet) -> str:
    """How a decision names the rules it saw (``action_request.policy_version``)."""
    return f"v{row.version}"


async def outcome_for(session: AsyncSession, subject: policy.Subject) -> policy.Outcome:
    row = await current(session)
    if row is None:
        return policy.NO_POLICY
    return policy.evaluate(policy.RuleSet.model_validate(row.rules), label(row), subject)


async def save(
    session: AsyncSession, ctx: OrgContext, rules: policy.RuleSet, note: str | None = None
) -> tuple[PolicySet, bool]:
    """Make ``rules`` the current version. The same rules as the current version return it
    unchanged (False); anything else adds a version (True)."""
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
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"policy:{ctx.org_id}"},
    )
    body = rules.model_dump(mode="json")
    previous = await current(session)
    if previous is not None and previous.rules == body:
        return previous, False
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
        },
    )
    return row, True
