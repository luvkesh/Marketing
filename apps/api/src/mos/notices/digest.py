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
from datetime import UTC, date, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.notices import ACTION, MAX_BRAND, WHATSAPP_ACTION
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, forbidden, not_found
from mos.core.money import format_minor
from mos.governance import approvals
from mos.governance import service as governance
from mos.governance.models import ActionRequest, Approval
from mos.notices import phone as phones
from mos.notices.models import CHANNELS, ApprovalDigest
from mos.outbox import service as outbox
from mos.tenancy.models import Brand, Organization

QUEUED: Final = "notices.digest.queued"
DEPARTMENT: Final = "governance"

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
    """The brand's open approvals this person may decide, soonest to expire first: their own
    requests only where they may approve them themselves (ADR-030)."""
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
    items: list[Item] = []
    for a, r in rows.all():
        if a.required_permission not in ctx.permissions:
            continue
        # One's own request is someone else's to decide, unless nobody else can (ADR-030).
        if approvals.is_own(r, ctx.user_id) and not await approvals.may_self_approve(
            session, ctx, a, r
        ):
            continue
        items.append(
            Item(
                approval_id=a.id,
                action_type=r.action_type,
                excerpt=excerpt(r.payload),
                estimated_cost_minor=r.estimated_cost_minor,
                currency=r.currency,
                expires_at=a.expires_at,
                low_risk=approvals.low_risk(r),
            )
        )
    return items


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
    # The app's money format (``format_minor`` mirrors the web's ``formatMinor``): "₹2,500.00".
    return f"about {format_minor(item.estimated_cost_minor, item.currency)}"


def link(
    web_url: str, org_id: UUID, brand_id: UUID, approval_id: UUID, for_user: UUID | None = None
) -> str:
    """The short link to one request. ``for_user`` names the person the digest went to, so a
    browser with several accounts signed in opens it as that person (the web's ``/a`` page);
    it is an id, never an address, and grants nothing."""
    path = f"{web_url.rstrip('/')}/a/{org_id}/{brand_id}/{approval_id}"
    return f"{path}?for={for_user}" if for_user else path


def place(business: str | None, brand_name: str, limit: int | None = None) -> str:
    """Where the requests wait, as "<business> · <brand>": two businesses can both have a
    brand called "Main". Only the brand when the business has its name or none is known.
    With ``limit``, the business's name is shortened first so the brand stays whole."""
    brand = " ".join(brand_name.split())
    org = " ".join((business or "").split())
    if not org or org.casefold() == brand.casefold():
        return brand[:limit] if limit else brand
    if limit is None:
        return f"{org} · {brand}"
    room = limit - len(brand) - len(" · ")
    if room < 4:
        return brand[:limit]
    if len(org) > room:
        org = org[: room - 1].rstrip() + "…"
    return f"{org} · {brand}"


def compose(
    brand_name: str,
    items: list[Item],
    *,
    web_url: str,
    org_id: UUID,
    brand_id: UUID,
    now: datetime,
    business: str | None = None,
    for_user: UUID | None = None,
) -> Digest:
    """The digest for one person and brand. ``items`` is not empty. ``business`` is the
    organization's name (said with the brand's); ``for_user`` the person it goes to, carried
    in each link (see ``link``)."""
    if not items:
        raise ValueError("nothing waits: no digest")
    count = len(items)
    noun = "request waits" if count == 1 else "requests wait"
    where = place(business, brand_name)
    subject = f"{count} {noun} for your approval at {where}"
    lines = [
        f"{count} {noun} for your yes or no at {where}.",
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
        lines.append(f"   {link(web_url, org_id, brand_id, item.approval_id, for_user)}")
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


# --- one digest a day: asked through the gateway, then sent once -----------------------


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a digest is for a person")
    return ctx.user_id


async def queue(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    day: date,
    web_url: str,
    channel: str = "email",
    now: datetime | None = None,
) -> ApprovalDigest:
    """Makes the person's digest for the day and asks the gateway to send it.

    By email it lists the requests. On WhatsApp (``channel="whatsapp"``, backlog I.1.4) it
    is one template message with the count, the brand's name and a button to the list, so
    it holds no request content; the person must have given their number first (409
    ``no_number``).

    Refused (409) when nothing waits for them (``nothing_waiting``), when the day already
    has its digest (``already_made``), or when the gateway does not allow it
    (``action_not_allowed``: a pause or a policy rule). An allowed digest is kept ``queued``
    with an outbox event; the send step (``send``) runs in the connector worker.
    """
    user_id = _person(ctx)
    if channel not in CHANNELS:
        raise ProblemError(422, "validation_failed", f"unknown channel {channel!r}")
    moment = now or datetime.now(UTC)
    made = await session.scalar(
        select(ApprovalDigest.id).where(
            ApprovalDigest.brand_id == brand_id,
            ApprovalDigest.user_id == user_id,
            ApprovalDigest.day == day,
            ApprovalDigest.channel == channel,
        )
    )
    if made is not None:
        raise ProblemError(409, "already_made", "today's digest was already made")
    items = await waiting_for(session, ctx, brand_id, moment)
    if not items:
        raise ProblemError(409, "nothing_waiting", "nothing waits for your approval")
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    if channel == "whatsapp" and await phones.mine(session, ctx) is None:
        raise ProblemError(409, "no_number", "give your WhatsApp number first")
    organization = await session.get(Organization, ctx.org_id)
    business = organization.name if organization is not None else None
    words = compose(
        brand.name,
        items,
        web_url=web_url,
        org_id=ctx.org_id,
        brand_id=brand_id,
        now=moment,
        business=business,
        for_user=user_id,
    )
    ids = [str(i) for i in words.approval_ids]
    payload: dict[str, Any] = (
        {"subject": words.subject, "text": words.text}
        if channel == "email"
        else {
            "count": len(ids),
            # The template has one ``{{brand}}``: it names the business too.
            "brand": place(business, brand.name, MAX_BRAND),
            "target": f"{ctx.org_id}.{brand_id}",
        }
    )
    submitted = await governance.submit(
        session,
        ctx,
        governance.ActionRequestIn(
            brand_id=brand_id,
            action_type=ACTION if channel == "email" else WHATSAPP_ACTION,
            department=DEPARTMENT,
            channel=channel,
            idempotency_key=f"approval-digest:{brand_id}:{user_id}:{day.isoformat()}:{channel}",
            payload={**payload, "user_id": str(user_id), "approval_ids": ids},
        ),
        governance.user_requester(ctx),
        # A digest that itself waited for an approval would be absurd: held means refused.
        open_approval=False,
    )
    asked = submitted.request
    if asked.decision != "allow":
        why = "; ".join(str(r.get("message", "")) for r in asked.reasons) or asked.decision
        raise ProblemError(409, "action_not_allowed", f"the digest was not allowed: {why}")
    row = ApprovalDigest(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        user_id=user_id,
        day=day,
        channel=channel,
        status="queued",
        approval_ids=[str(i) for i in words.approval_ids],
        request_count=len(words.approval_ids),
        action_request_id=asked.id,
        created_at=moment,
    )
    session.add(row)
    await session.flush()
    data = {
        "brand_id": str(brand_id),
        "day": day.isoformat(),
        "channel": channel,
        "requests": row.request_count,
        "action_request_id": str(asked.id),
    }
    await audit.record(session, ctx, QUEUED, "approval_digest", row.id, data)
    await outbox.emit(session, ctx, QUEUED, "approval_digest", row.id, data, brand_id=brand_id)
    return row
