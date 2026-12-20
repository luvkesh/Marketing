"""A person's own WhatsApp number for notices from the product (backlog I.1.4).

The person enters it themselves while signed in and agrees to get their approval digest
there; that is the opt-in, kept with its time. Only they can read, change or remove it, and
it is shown back masked. The number never enters an action request or the audit log: the
send step reads it here for the one call.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.notices import PHONE
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.notices.models import NoticePhone

SAVED = "notices.phone.saved"
REMOVED = "notices.phone.removed"


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a number belongs to a person")
    return ctx.user_id


def normalize(raw: str) -> str:
    """The number with its country code, spaces, dashes and brackets taken out."""
    text = "".join(c for c in raw.strip() if c not in " -()\u00a0")
    if not PHONE.fullmatch(text):
        raise ProblemError(
            422,
            "invalid_phone",
            "write the number with its country code, such as +919876543210",
        )
    return text


def masked(phone: str) -> str:
    """Enough to recognize one's own number: the country side and the last two digits."""
    return f"{phone[:3]}{'•' * (len(phone) - 5)}{phone[-2:]}"


async def of(session: AsyncSession, org_id: UUID, user_id: UUID) -> NoticePhone | None:
    found: NoticePhone | None = await session.scalar(
        select(NoticePhone).where(
            NoticePhone.organization_id == org_id, NoticePhone.user_id == user_id
        )
    )
    return found


async def mine(session: AsyncSession, ctx: OrgContext) -> NoticePhone | None:
    return await of(session, ctx.org_id, _person(ctx))


async def save(
    session: AsyncSession,
    ctx: OrgContext,
    raw: str,
    *,
    consent: bool,
    now: datetime | None = None,
) -> NoticePhone:
    """Keeps the signed-in person's number. ``consent`` must be given each time the number
    is set: it is their yes to WhatsApp messages from the product on that number."""
    user_id = _person(ctx)
    if not consent:
        raise ProblemError(
            422, "consent_required", "agree to get WhatsApp messages on this number first"
        )
    phone = normalize(raw)
    moment = now or datetime.now(UTC)
    row = await of(session, ctx.org_id, user_id)
    if row is None:
        row = NoticePhone(
            organization_id=ctx.org_id, user_id=user_id, phone=phone, consented_at=moment
        )
        session.add(row)
    else:
        row.phone = phone
        row.consented_at = moment
    await session.flush()
    await audit.record(
        session, ctx, SAVED, "notice_phone", row.id, {"ending": phone[-2:], "consent": True}
    )
    return row


async def remove(session: AsyncSession, ctx: OrgContext) -> bool:
    """Removes the person's number (their opt-out). False when there was none."""
    row = await mine(session, ctx)
    if row is None:
        return False
    row_id = row.id
    await session.delete(row)
    await session.flush()
    await audit.record(session, ctx, REMOVED, "notice_phone", row_id, {})
    return True
