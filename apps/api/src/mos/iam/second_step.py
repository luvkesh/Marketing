"""The second step of signing in, by the method each person picks: an authenticator app
(at the sign-in provider), a text code or a WhatsApp code (sent by this app).

WorkOS AuthKit's hosted sign-in asks only for app codes (docs read 2026-12-20:
workos.com/docs/authkit/mfa); its text codes are US-only and it has no WhatsApp. So text and
WhatsApp codes are this app's own: ``start`` sends a code, ``verify`` checks it. With
MOS_SECOND_STEP=own the app's own sign-in screens ask for it on every sign-in.

Rules, all in code (no model decides anything here):
- six digits from ``secrets``, stored only as an HMAC (key derived from the contact hash key);
- a code works once, for ten minutes, and five wrong tries spend it;
- at most three codes per person in ten minutes and ten a day, whatever the channel;
- a number is kept only after the person types back a code sent to it.
"""

import hashlib
import hmac
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session, user_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.iam.code_senders import Channel, CodeSender
from mos.iam.models import Membership, SecondStepChallenge, SecondStepPhone
from mos.iam.two_step import SecondFactors

Method = Literal["app", "sms", "whatsapp"]
Purpose = Literal["sign_in", "enrol"]

CODE_TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5
SENDS_PER_WINDOW = 3
SEND_WINDOW = timedelta(minutes=10)
SENDS_PER_DAY = 10
_E164 = re.compile(r"^\+[1-9][0-9]{6,14}$")


@dataclass(frozen=True)
class MethodInfo:
    method: Method
    # Masked number for text and WhatsApp ("•••• 4321"), None for the app.
    sent_to: str | None
    added_at: datetime | None


@dataclass(frozen=True)
class Started:
    challenge_id: UUID
    method: Method
    sent_to: str | None
    expires_in: int


def mask(phone_e164: str) -> str:
    return "•••• " + phone_e164[-4:]


def normalize_phone(raw: str) -> str:
    """ "+91 98765-43210" -> "+919876543210"; anything that isn't a full international
    number is refused (the form puts the country's calling code in front)."""
    phone = re.sub(r"[\s().-]", "", raw)
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    if not _E164.fullmatch(phone):
        raise ProblemError(
            422, "phone_invalid", "enter the full number with the country code, like +91..."
        )
    return phone


class SecondStep:
    def __init__(
        self,
        maker: async_sessionmaker[AsyncSession],
        settings: Settings,
        senders: Mapping[Channel, CodeSender],
        factors: SecondFactors | None,
    ) -> None:
        self._maker = maker
        self._key = settings.second_step_code_key
        self._senders = senders
        self._factors = factors

    @property
    def channels(self) -> list[Channel]:
        """Channels this deployment can send codes by."""
        return sorted(self._senders)

    def _hash(self, challenge_id: UUID, code: str) -> str:
        msg = f"{challenge_id}:{code}".encode()
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    async def _app_factor(self, subject: str) -> str | None:
        if self._factors is None or not subject:
            return None
        found = await self._factors.factors(subject)
        return found[0].id if found else None

    async def methods(self, user_id: UUID, subject: str) -> list[MethodInfo]:
        out: list[MethodInfo] = []
        if self._factors is not None and subject:
            found = await self._factors.factors(subject)
            if found:
                added = datetime.fromtimestamp(min(f.added_at for f in found), UTC)
                out.append(MethodInfo("app", None, added))
        async with user_session(user_id, self._maker) as session:
            phones = await session.scalars(
                select(SecondStepPhone)
                .where(SecondStepPhone.user_id == user_id)
                .order_by(SecondStepPhone.channel)
            )
            for phone in phones:
                if phone.channel in self._senders:
                    channel: Method = "sms" if phone.channel == "sms" else "whatsapp"
                    out.append(MethodInfo(channel, mask(phone.phone_e164), phone.verified_at))
        return out

    async def _limit(self, session: AsyncSession, user_id: UUID, now: datetime) -> None:
        def since(start: datetime) -> Any:
            return (
                select(func.count())
                .select_from(SecondStepChallenge)
                .where(
                    SecondStepChallenge.user_id == user_id,
                    SecondStepChallenge.created_at > start,
                )
            )

        recent = await session.scalar(since(now - SEND_WINDOW)) or 0
        today = await session.scalar(since(now - timedelta(days=1))) or 0
        if recent >= SENDS_PER_WINDOW or today >= SENDS_PER_DAY:
            raise ProblemError(
                429, "second_step_too_many", "too many codes asked for; wait a few minutes"
            )

    async def _send(self, user_id: UUID, purpose: Purpose, channel: Channel, phone: str) -> Started:
        sender = self._senders.get(channel)
        if sender is None:
            raise ProblemError(404, "second_step_method_not_offered", "that method isn't offered")
        now = datetime.now(UTC)
        code = f"{secrets.randbelow(10**6):06d}"
        async with user_session(user_id, self._maker) as session:
            await session.execute(  # one count-and-insert at a time per person
                select(func.pg_advisory_xact_lock(func.hashtextextended(f"2fa:{user_id}", 0)))
            )
            await self._limit(session, user_id, now)
            row_id = uuid7()
            row = SecondStepChallenge(
                id=row_id,
                user_id=user_id,
                purpose=purpose,
                channel=channel,
                phone_e164=phone,
                code_hash=self._hash(row_id, code),
                expires_at=now + CODE_TTL,
                created_at=now,
            )
            session.add(row)
        # Committed first: a lost answer from the sender still counts toward the limit.
        await sender.send(phone, code)
        return Started(row.id, channel, mask(phone), int(CODE_TTL.total_seconds()))

    async def start(self, user_id: UUID, subject: str, method: Method) -> Started:
        """Sends a sign-in code by ``method`` (or opens an app challenge)."""
        if method == "app":
            factor = await self._app_factor(subject)
            if factor is None or self._factors is None:
                raise ProblemError(404, "second_step_method_not_set_up", "no app is set up")
            now = datetime.now(UTC)
            async with user_session(user_id, self._maker) as session:
                await self._limit(session, user_id, now)
                provider_id = await self._factors.challenge(factor)
                row = SecondStepChallenge(
                    user_id=user_id,
                    purpose="sign_in",
                    channel="app",
                    provider_challenge_id=provider_id,
                    expires_at=now + CODE_TTL,
                    created_at=now,
                )
                session.add(row)
                await session.flush()
            return Started(row.id, "app", None, int(CODE_TTL.total_seconds()))
        async with user_session(user_id, self._maker) as session:
            phone = await session.scalar(
                select(SecondStepPhone.phone_e164).where(
                    SecondStepPhone.user_id == user_id, SecondStepPhone.channel == method
                )
            )
        if phone is None:
            raise ProblemError(404, "second_step_method_not_set_up", "that number isn't set up")
        return await self._send(user_id, "sign_in", method, phone)

    async def start_enrol(self, user_id: UUID, channel: Channel, raw_phone: str) -> Started:
        """Sends a code to a new number; it is kept once the code comes back."""
        return await self._send(user_id, "enrol", channel, normalize_phone(raw_phone))

    async def verify(self, user_id: UUID, challenge_id: UUID, code: str, purpose: Purpose) -> bool:
        """True once, for the right code in time. Wrong codes count toward five tries."""
        code = code.strip().replace(" ", "")
        now = datetime.now(UTC)
        async with user_session(user_id, self._maker) as session:
            row = await session.scalar(
                select(SecondStepChallenge)
                .where(
                    SecondStepChallenge.id == challenge_id,
                    SecondStepChallenge.user_id == user_id,
                    SecondStepChallenge.purpose == purpose,
                )
                .with_for_update()
            )
            if row is None or row.used_at is not None or row.expires_at <= now:
                return False
            if row.attempts >= MAX_ATTEMPTS:
                return False
            row.attempts += 1
            if row.channel == "app":
                ok = (
                    self._factors is not None
                    and row.provider_challenge_id is not None
                    and code.isdigit()
                    and await self._factors.verify(row.provider_challenge_id, code)
                )
            else:
                ok = row.code_hash is not None and hmac.compare_digest(
                    row.code_hash, self._hash(row.id, code)
                )
            locked = not ok and row.attempts >= MAX_ATTEMPTS
            if ok:
                row.used_at = now
                if purpose == "enrol" and row.phone_e164 is not None:
                    await session.execute(
                        delete(SecondStepPhone).where(
                            SecondStepPhone.user_id == user_id,
                            SecondStepPhone.channel == row.channel,
                        )
                    )
                    session.add(
                        SecondStepPhone(
                            user_id=user_id,
                            channel=row.channel,
                            phone_e164=row.phone_e164,
                            verified_at=now,
                        )
                    )
            channel = row.channel
        if ok and purpose == "enrol":
            await record(self._maker, user_id, "user.second_step_added", {"method": channel})
        elif ok:
            await record(self._maker, user_id, "user.second_step_passed", {"method": channel})
        elif locked:
            await record(self._maker, user_id, "user.second_step_locked", {"method": channel})
        return ok

    async def remove(self, user_id: UUID, channel: Channel) -> bool:
        async with user_session(user_id, self._maker) as session:
            gone = await session.execute(
                delete(SecondStepPhone)
                .where(SecondStepPhone.user_id == user_id, SecondStepPhone.channel == channel)
                .returning(SecondStepPhone.id)
            )
            removed = gone.first() is not None
        if removed:
            await record(self._maker, user_id, "user.second_step_removed", {"method": channel})
        return removed


async def record(
    maker: async_sessionmaker[AsyncSession], user_id: UUID, action: str, data: dict[str, Any]
) -> int:
    """A person's sign-in change goes into the activity history of each organization they
    are an active member of, since its owners rely on their members' sign-in."""
    async with user_session(user_id, maker) as session:
        orgs = list(
            await session.scalars(
                select(Membership.organization_id)
                .where(Membership.user_id == user_id, Membership.status == "active")
                .order_by(Membership.organization_id)
            )
        )
    for org_id in orgs:
        ctx = OrgContext(org_id=org_id, actor_type="user", actor_id=user_id, user_id=user_id)
        async with tenant_session(ctx, maker) as session:
            await audit.record(session, ctx, action, "user", user_id, data)
    return len(orgs)
