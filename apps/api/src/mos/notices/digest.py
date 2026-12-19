"""The daily approval digest (backlog I.1.3): what waits for one person, in words.

All of it is code. ``waiting_for`` lists a brand's open approvals that the person may
decide: they hold the permission each approval asks for, may see the brand, and did not ask
for the action themselves (creator is not the reviewer). ``compose`` turns them into a
subject and a plain text with one link per request. A link is the web app's short address
``/a/<org>/<brand>/<approval>``: it carries no right to decide, asks for sign-in and opens
the request's page, so a forwarded digest approves nothing.

The digest names the kind of action, the first words of its content, its estimated cost
and how long is left. It never holds a customer's address or number: those never enter an
action request's payload (the connector worker gets them for the one call).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import forbidden, not_found
from mos.core.money import to_decimal
from mos.governance import approvals
from mos.governance.models import ActionRequest, Approval

# Requests listed in one digest; the rest are counted.
MAX_ITEMS: Final = 10
EXCERPT: Final = 80
# Payload fields that say what the content is, in the order tried.
_WORDS: Final = ("title", "subject", "headline", "name", "text", "body")


@dataclass(frozen=True)
class Item:
    approval_id: UUID
    action_type: str
    excerpt: str | None
    estimated_cost_minor: int | None
    currency: str | None
    expires_at: datetime
    low_risk: bool


@dataclass(frozen=True)
class Digest:
    subject: str
    text: str
    # Every waiting request, listed or only counted.
    approval_ids: tuple[UUID, ...]


def excerpt(payload: dict[str, Any]) -> str | None:
    """The first words of the content, on one line."""
    for key in _WORDS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            line = " ".join(value.split())
            return line if len(line) <= EXCERPT else line[: EXCERPT - 1].rstrip() + "…"
    return None


async def waiting_for(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, now: datetime
) -> list[Item]:
    """The brand's open approvals this person may decide, soonest to expire first."""
    if ctx.user_id is None:
        raise forbidden(approvals.REQUIRED_PERMISSION)
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise not_found("brand")
    rows = await session.execute(
        select(Approval, ActionRequest)
        .join(ActionRequest, ActionRequest.id == Approval.action_request_id)
        .where(Approval.brand_id == brand_id, approvals.with_status("pending", now))
        .order_by(Approval.expires_at, Approval.id)
    )
    mine = str(ctx.user_id)
    return [
        Item(
            approval_id=a.id,
            action_type=r.action_type,
            excerpt=excerpt(r.payload),
            estimated_cost_minor=r.estimated_cost_minor,
            currency=r.currency,
            expires_at=a.expires_at,
            low_risk=approvals.low_risk(r),
        )
        for a, r in rows.all()
        if a.required_permission in ctx.permissions
        and not (r.requester_type == "user" and r.requester_ref == mine)
    ]


def _left(expires_at: datetime, now: datetime) -> str:
    minutes = max(int((expires_at - now).total_seconds() // 60), 0)
    if minutes >= 120:
        return f"{minutes // 60} hours left"
    if minutes >= 60:
        return "1 hour left"
    return "less than an hour left"


def _cost(item: Item) -> str | None:
    if not item.estimated_cost_minor or not item.currency:
        return None
    return f"about {item.currency} {to_decimal(item.estimated_cost_minor, item.currency):,}"


def link(web_url: str, org_id: UUID, brand_id: UUID, approval_id: UUID) -> str:
    return f"{web_url.rstrip('/')}/a/{org_id}/{brand_id}/{approval_id}"


def compose(
    brand_name: str,
    items: list[Item],
    *,
    web_url: str,
    org_id: UUID,
    brand_id: UUID,
    now: datetime,
) -> Digest:
    """The digest for one person and brand. ``items`` is not empty."""
    if not items:
        raise ValueError("nothing waits: no digest")
    count = len(items)
    noun = "request waits" if count == 1 else "requests wait"
    subject = f"{count} {noun} for your approval at {brand_name}"
    lines = [
        f"{count} {noun} for your yes or no at {brand_name}.",
        "Open a request to read it, then approve or reject it. You will be asked to sign in.",
        "",
    ]
    for number, item in enumerate(items[:MAX_ITEMS], start=1):
        facts = [approvals.action_label(item.action_type)]
        if item.excerpt:
            facts.append(f"“{item.excerpt}”")
        cost = _cost(item)
        if cost:
            facts.append(cost)
        facts.append(_left(item.expires_at, now))
        lines.append(f"{number}. {', '.join(facts)}")
        lines.append(f"   {link(web_url, org_id, brand_id, item.approval_id)}")
    if count > MAX_ITEMS:
        lines.append(f"And {count - MAX_ITEMS} more.")
    lines += [
        "",
        f"Everything that waits: {web_url.rstrip('/')}/o/{org_id}/b/{brand_id}/approvals",
    ]
    together = sum(1 for i in items if i.low_risk)
    if together >= 2:
        lines.append(f"{together} of them can be ticked there and approved together.")
    return Digest(subject[:200], "\n".join(lines) + "\n", tuple(i.approval_id for i in items))
