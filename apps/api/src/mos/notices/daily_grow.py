"""The Daily Grow by email: the brand's morning page in words, to a person who asked for it.

A person who may read the brand's results turns it on for themselves (a scheduled task of
kind ``daily_grow``, best at 8 in the morning). Each morning ``queue`` reads the same page
the app shows (``marketing_review.daily.edition``, live numbers only), turns it into a
subject and a plain text with ``compose`` and asks the Action Gateway for
``email.daily_grow``. An allowed email is kept ``queued`` with an outbox event; the
connector worker sends it once (``sending.send_daily``), from the product's own sender to the
address the person signs in with.

All of it is code. Every number is the page's own ``MetricValue``: one that is unavailable
says so with its reason, never a zero, and a change is only said when the page has one. The
email holds no customer's name, address or number: the page has none.
"""

from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.notices import DAILY_ACTION, MAX_SUBJECT, MAX_TEXT
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, forbidden, not_found
from mos.core.money import exponent, format_minor
from mos.customers.groups import brand_zone
from mos.governance import service as governance
from mos.marketing_review import daily
from mos.notices.digest import place
from mos.notices.models import DailyGrowNotice
from mos.outbox import service as outbox
from mos.tenancy.models import Brand, Organization

NAME: Final = "The Daily Grow"
LINE: Final = "Your business on one page, every morning."
# What the page needs, and so what the email needs.
PERMISSION: Final = "analytics.read"
QUEUED: Final = "notices.daily_grow.queued"
DEPARTMENT: Final = "analytics"
# Rows listed per section; the rest are counted.
MAX_ROWS: Final = 5


# Channel names as the web says them (lib/integrations.ts channelName); others are spelled
# from their key.
_CHANNELS: Final = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "youtube": "YouTube",
    "whatsapp": "WhatsApp",
    "linkedin": "LinkedIn",
    "x": "X",
    "tiktok": "TikTok",
    "google_ads": "Google Ads",
    "meta_ads": "Meta ads",
    "google_business": "Google Business Profile",
}


def channel(key: str) -> str:
    named = _CHANNELS.get(key)
    if named:
        return named
    words = key.replace("_", " ")
    return words[:1].upper() + words[1:]


def _decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _grouped(number: Decimal) -> str:
    if number == number.to_integral_value():
        return f"{int(number):,}"
    return f"{number.quantize(Decimal('0.01')):,f}"


def number(value: dict[str, Any]) -> str:
    """A ``MetricValue`` as people read it: "₹1,299.50", "4.25%", "1,200", or "not known
    yet (<reason>)" when it is unavailable."""
    if value.get("status") != "ok" or value.get("value") is None:
        reason = value.get("reason")
        return f"not known yet ({reason})" if reason else "not known yet"
    found = _decimal(value["value"])
    if found is None:
        return str(value["value"])
    unit, currency = value.get("unit"), value.get("currency")
    if unit == "currency" and currency:
        minor = int((found.scaleb(exponent(currency))).to_integral_value())
        return format_minor(minor, currency)
    if unit == "percent":
        return f"{found.quantize(Decimal('0.1')).normalize():f}%"
    if unit == "ratio":
        return f"{found.quantize(Decimal('0.01')):f} times"
    if unit == "days":
        return f"{_grouped(found)} {'day' if found == 1 else 'days'}"
    return _grouped(found)


def change(fact: dict[str, Any]) -> str | None:
    """ "up 12% on the day before", or None when the page gives no change."""
    value = fact.get("change") or {}
    if value.get("status") != "ok" or value.get("value") is None:
        return None
    pct = _decimal(value["value"])
    if pct is None:
        return None
    rounded = abs(pct).quantize(Decimal("1"))
    if rounded == 0:
        return "the same as the day before"
    return f"{'up' if pct > 0 else 'down'} {rounded}% on the day before"


def _long(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B %Y}"


def _with_change(text: str, fact: dict[str, Any]) -> str:
    said = change(fact)
    return f"{text}, {said}" if said else text


def _numbers(page: dict[str, Any]) -> list[str]:
    lines = []
    for fact in page["numbers"]:
        if fact["kind"] == "orders":
            count = number(fact[daily.LABELS[0]])
            worth = number(fact[f"value_{daily.LABELS[0]}"])
            text = f"{fact['label']}: {count}, worth {worth}"
        else:
            text = f"{fact['label']}: {number(fact[daily.LABELS[0]])}"
        lines.append(f"- {_with_change(text, fact)}")
    return lines


def _came_from(page: dict[str, Any]) -> list[str]:
    sales = page["sales_by_channel"]
    if sales.get("status") != "ok":
        reason = sales.get("reason")
        return [f"- Not known yet ({reason})" if reason else "- Not known yet"]
    rows = sales.get("by_channel") or []
    if not rows:
        return ["- No sale came through a visit we could see."]
    lines = []
    for row in rows[:MAX_ROWS]:
        orders = row["orders"]
        noun = "order" if orders == 1 else "orders"
        lines.append(f"- {channel(row['channel'])}: {number(row['sales'])} from {orders} {noun}")
    if len(rows) > MAX_ROWS:
        lines.append(f"- And {len(rows) - MAX_ROWS} more places.")
    return lines


def _post_sales(page: dict[str, Any]) -> list[str]:
    found = page.get("post_sales") or {}
    posts = [p for p in found.get("posts") or [] if p.get("orders")]
    if not posts:
        return []
    lines = ["", "What posts brought in"]
    for post in posts[:MAX_ROWS]:
        noun = "order" if post["orders"] == 1 else "orders"
        topic = post.get("topic") or "A post"
        lines.append(f"- {topic}: {number(post['sales'])} from {post['orders']} {noun}")
    return lines


def _posted(page: dict[str, Any]) -> list[str]:
    posts = page["posts"]
    if not posts:
        return []
    lines = ["", "Posted yesterday"]
    for post in posts[:MAX_ROWS]:
        seen = post.get("impressions") or {}
        views = (
            f"{number(seen)} views"
            if seen.get("status") == "ok"
            else "views not sent by the platform yet"
        )
        lines.append(f"- {channel(post['channel'])}: {views}")
    if len(posts) > MAX_ROWS:
        lines.append(f"- And {len(posts) - MAX_ROWS} more.")
    return lines


def _waiting(page: dict[str, Any]) -> list[str]:
    lines = []
    for fact in page["waiting"]:
        value = fact["now"]
        if value.get("status") == "ok" and _decimal(value.get("value")) not in (None, 0):
            lines.append(f"- {fact['label']}: {number(value)}")
    if not lines:
        return []
    return ["", "Waiting on you", *lines]


def _actions(page: dict[str, Any]) -> list[str]:
    actions = page["actions"]
    if not actions:
        return []
    lines = ["", "Do today"]
    for n, action in enumerate(actions, start=1):
        lines.append(f"{n}. {action['title']}. {action['why']}")
    return lines


def compose(
    page: dict[str, Any],
    brand_name: str,
    *,
    web_url: str,
    org_id: UUID,
    brand_id: UUID,
    business: str | None = None,
) -> tuple[str, str]:
    """The email's subject and plain text, from the page ``daily.edition`` made."""
    where = place(business, brand_name)
    today: date = page["today"]
    yesterday: date = page["day"]
    subject = f"{NAME} for {where}, {today:%A} {today.day} {today:%B}"
    lines = [
        f"{NAME}: {where}",
        f"{_long(today)}. {LINE}",
        "",
        f"Yesterday, {_long(yesterday)}",
        *_numbers(page),
        "",
        "Where sales came from",
        *_came_from(page),
        *_post_sales(page),
        *_posted(page),
        *_waiting(page),
        *_actions(page),
        "",
        f"The whole page: {web_url.rstrip('/')}/o/{org_id}/b/{brand_id}/daily",
        "",
        f"You get this because you asked for {NAME} by email. You can stop it on the page.",
    ]
    text = "\n".join(lines) + "\n"
    return subject[:MAX_SUBJECT], text[:MAX_TEXT]


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "the morning email is for a person")
    return ctx.user_id


async def queue(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    web_url: str,
    now: datetime | None = None,
) -> DailyGrowNotice:
    """Makes the person's morning email for today (in the brand's time zone) and asks the
    gateway to send it.

    Refused (409) when today already has its email (``already_made``) or when the gateway
    does not allow it (``action_not_allowed``: a pause or a policy rule). Only the live
    page is sent: practice numbers never leave the app.
    """
    user_id = _person(ctx)
    if PERMISSION not in ctx.permissions:
        raise forbidden(PERMISSION)
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise not_found("brand")
    moment = now or datetime.now(UTC)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    day = moment.astimezone(brand_zone(brand)).date()
    made = await session.scalar(
        select(DailyGrowNotice.id).where(
            DailyGrowNotice.brand_id == brand_id,
            DailyGrowNotice.user_id == user_id,
            DailyGrowNotice.day == day,
        )
    )
    if made is not None:
        raise ProblemError(409, "already_made", "today's email was already made")
    page = await daily.edition(session, ctx, brand_id, realm="live", now=moment)
    organization = await session.get(Organization, ctx.org_id)
    subject, text = compose(
        page,
        brand.name,
        web_url=web_url,
        org_id=ctx.org_id,
        brand_id=brand_id,
        business=organization.name if organization is not None else None,
    )
    submitted = await governance.submit(
        session,
        ctx,
        governance.ActionRequestIn(
            brand_id=brand_id,
            action_type=DAILY_ACTION,
            department=DEPARTMENT,
            channel="email",
            idempotency_key=f"daily-grow:{brand_id}:{user_id}:{day.isoformat()}",
            payload={
                "subject": subject,
                "text": text,
                "user_id": str(user_id),
                "day": day.isoformat(),
                "method": page["method"],
            },
        ),
        governance.user_requester(ctx),
        # A morning email that waited for an approval would come in the afternoon.
        open_approval=False,
    )
    asked = submitted.request
    if asked.decision != "allow":
        why = "; ".join(str(r.get("message", "")) for r in asked.reasons) or asked.decision
        raise ProblemError(409, "action_not_allowed", f"the email was not allowed: {why}")
    row = DailyGrowNotice(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        user_id=user_id,
        day=day,
        status="queued",
        action_request_id=asked.id,
        created_at=moment,
    )
    session.add(row)
    await session.flush()
    data = {"brand_id": str(brand_id), "day": day.isoformat(), "action_request_id": str(asked.id)}
    await audit.record(session, ctx, QUEUED, "daily_grow_notice", row.id, data)
    await outbox.emit(session, ctx, QUEUED, "daily_grow_notice", row.id, data, brand_id=brand_id)
    return row
