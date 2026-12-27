"""Keeping the brand's Google Business Profile up to date (growth feature "listing upkeep").

A person asks for one change to the listing: an offer or an update post, the week's opening
hours, the hours of one special day (a festival, a holiday), or a photo from the brand's
library. It is checked here, kept as a ``listing_update`` and goes out only as an action
through the Action Gateway, asked as that person with their permissions when it is sent: a
pause or a rule of the brand's controls stops it, a rule that needs an approval holds it.
The listing update workflow has the connector worker send it with a single-use execution
token, and it is ``live`` only once the platform's read confirms it. Each attempt is its
own gateway request (``listing-update:<id>:<n>``), so one request makes at most one change
(constraint 10).

Routine (AUTONOMY_POLICY.md, ``listing_routine@1``): one special day's hours and a photo
from the library. An offer (a price promise), an update post and the regular hours never
are.

What Google's API takes (read 2026-12-19, connectors/simulated/README.md): an offer post
needs a title and its first and last day; a button's link is ignored on an offer; special
hours need regular hours on the listing; a photo other than the cover or the profile photo
has a short edge of at least 250 pixels and at least 10,240 bytes. Answering the questions
people ask on a listing is not offered: Google closed that API on 2025-11-03.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import pairwise
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import licences
from mos.creative.models import AssetVersion, CreativeAsset
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.listing.models import FINAL, MAX_ATTEMPTS, MAX_SUMMARY, MAX_TITLE, ListingUpdate
from mos.outbox import service as outbox

RULE: Final = "listing_routine@1"
DEPARTMENT: Final = "organic_social"
POST: Final = "content.listing_post"
HOURS: Final = "content.listing_hours"
PHOTO: Final = "content.listing_photo"
ACTIONS: Final[dict[str, str]] = {
    "offer": POST,
    "update": POST,
    "hours": HOURS,
    "special_hours": HOURS,
    "photo": PHOTO,
}
ROUTINE_KINDS: Final = frozenset({"special_hours", "photo"})
RATE_LIMIT_FLOOR: Final = 30.0
DAYS: Final = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
# Photo categories of accounts.locations.media (LocationAssociation.Category).
PHOTO_CATEGORIES: Final = (
    "COVER",
    "PROFILE",
    "EXTERIOR",
    "INTERIOR",
    "PRODUCT",
    "AT_WORK",
    "FOOD_AND_DRINK",
    "MENU",
    "COMMON_AREA",
    "ROOMS",
    "TEAMS",
    "ADDITIONAL",
)
# Photos other than the cover and the profile photo (Google's reference).
PHOTO_MIN_EDGE: Final = 250
PHOTO_MIN_BYTES: Final = 10_240
PHOTO_TYPES: Final = ("image/jpeg", "image/png")

Day = Literal["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$")]
Https = Annotated[str, Field(pattern=r"^https://[^\s]+$", max_length=500)]
ButtonAction = Literal["BOOK", "ORDER", "SHOP", "LEARN_MORE", "SIGN_UP", "CALL"]
PhotoCategory = Literal[PHOTO_CATEGORIES]  # type: ignore[valid-type]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class OfferIn(_In):
    kind: Literal["offer"]
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    summary: str = Field(min_length=1, max_length=MAX_SUMMARY)
    coupon_code: str | None = Field(default=None, min_length=1, max_length=100)
    redeem_url: Https | None = None
    terms: str | None = Field(default=None, min_length=1, max_length=5_000)
    starts_on: date
    ends_on: date


class Button(_In):
    action: ButtonAction
    url: Https | None = None

    @model_validator(mode="after")
    def _link(self) -> "Button":
        if (self.action == "CALL") != (self.url is None):
            raise ValueError("a button needs a link, except Call, which uses the listing's phone")
        return self


class UpdateIn(_In):
    kind: Literal["update"]
    summary: str = Field(min_length=1, max_length=MAX_SUMMARY)
    button: Button | None = None


class Period(_In):
    day: Day
    open: Clock
    close: Clock


class HoursIn(_In):
    """The whole week: a day with no period is closed that day."""

    kind: Literal["hours"]
    periods: list[Period] = Field(min_length=1, max_length=21)


class SpecialHoursIn(_In):
    kind: Literal["special_hours"]
    day: date
    closed: bool = False
    open: Clock | None = None
    close: Clock | None = None
    name: str | None = Field(default=None, min_length=1, max_length=100)


class PhotoIn(_In):
    kind: Literal["photo"]
    asset_version_id: UUID
    category: PhotoCategory = "ADDITIONAL"


Change = Annotated[
    OfferIn | UpdateIn | HoursIn | SpecialHoursIn | PhotoIn, Field(discriminator="kind")
]


@dataclass(frozen=True)
class Requested:
    update: ListingUpdate
    created: bool


@dataclass(frozen=True)
class Attempt:
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


def attempt_key(row: ListingUpdate, n: int) -> str:
    return f"listing-update:{row.id}:{n}"


def routine(kind: str) -> bool:
    return kind in ROUTINE_KINDS


def _bad(detail: str, code: str = "validation_failed") -> ProblemError:
    return ProblemError(422, code, detail)


def _minutes(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:])


def _span(open_at: str, close_at: str, what: str) -> tuple[int, int]:
    """Minutes from the day's midnight to opening and to closing. A closing time before the
    opening time is on the next day (open 18:00, close 01:00), as Google's ``closeDay`` and
    a special period's ``endDate`` allow."""
    opens, closes = _minutes(open_at), _minutes(close_at)
    if open_at == "24:00":
        raise _bad(f"{what}: opening is at 23:59 at the latest")
    if closes == opens:
        raise _bad(f"{what}: closing must not be at the opening time")
    return opens, closes if closes > opens else closes + 24 * 60


def checked(change: Change, today: date) -> tuple[dict[str, Any], date | None, date | None]:
    """The change's content as kept, with its first and last day. Deterministic checks only:
    dates, hours that make sense, no overlapping periods."""
    match change:
        case OfferIn():
            if change.ends_on < change.starts_on:
                raise _bad("the offer's last day is before its first day")
            if change.ends_on < today:
                raise _bad("the offer has already ended")
            content = change.model_dump(mode="json", exclude={"kind", "starts_on", "ends_on"})
            return content, change.starts_on, change.ends_on
        case UpdateIn():
            return change.model_dump(mode="json", exclude={"kind"}), None, None
        case HoursIn():
            # Each period as minutes from Monday 00:00; one past midnight runs into the next
            # day, and Sunday's into Monday.
            week = 7 * 24 * 60
            spans: list[tuple[int, int, str]] = []
            for p in change.periods:
                opens, closes = _span(p.open, p.close, p.day.title())
                base = DAYS.index(p.day) * 24 * 60
                spans.append((base + opens, base + closes, p.day))
            spans.sort()
            looped = [(a + week, b + week, d) for a, b, d in spans[:1]]
            for a, b in pairwise([*spans, *looped]):
                if a[1] > b[0]:
                    raise _bad(f"{b[2].title()}: two opening periods overlap")
            ordered = sorted(change.periods, key=lambda p: (DAYS.index(p.day), _minutes(p.open)))
            return {"periods": [p.model_dump() for p in ordered]}, None, None
        case SpecialHoursIn():
            if change.day < today:
                raise _bad("that day has passed")
            if change.closed:
                if change.open is not None or change.close is not None:
                    raise _bad("a closed day has no opening hours")
            elif change.open is None or change.close is None:
                raise _bad("say when it opens and closes that day, or that it is closed")
            else:
                _span(change.open, change.close, "That day")
            content = change.model_dump(mode="json", exclude={"kind", "day"})
            return content, change.day, change.day
        case PhotoIn():
            return {"category": change.category}, None, None
    raise _bad("unknown kind of change")  # pragma: no cover (the union is closed)


async def _photo(
    session: AsyncSession, brand_id: UUID, change: PhotoIn, today: date
) -> tuple[AssetVersion, dict[str, Any]]:
    version = await session.get(AssetVersion, change.asset_version_id)
    if version is None or version.brand_id != brand_id:
        raise not_found("asset version")
    asset = await session.get(CreativeAsset, version.asset_id)
    assert asset is not None  # noqa: S101 (composite FK)
    if asset.kind not in ("image", "logo") or version.detected_type not in PHOTO_TYPES:
        raise _bad("a listing photo is a JPEG or PNG picture from the library", "photo_not_usable")
    if version.status != "stored" or asset.status != "active":
        raise _bad("this picture is not ready to use", "photo_not_usable")
    licence = (await licences.current(session, [asset.id])).get(asset.id)
    state = licences.state(licence, today)
    if state not in ("valid", "expiring"):
        raise _bad(f"the picture's licence is {state.replace('_', ' ')}", "photo_not_licensed")
    width, height = version.width or 0, version.height or 0
    if change.category not in ("COVER", "PROFILE") and (
        min(width, height) < PHOTO_MIN_EDGE or version.size_bytes < PHOTO_MIN_BYTES
    ):
        raise _bad(
            f"Google takes photos of at least {PHOTO_MIN_EDGE} pixels on the short edge and "
            f"{PHOTO_MIN_BYTES:,} bytes",
            "photo_too_small",
        )
    facts = {
        "asset_id": str(asset.id),
        "asset_version_id": str(version.id),
        "sha256": version.sha256,
        "content_type": version.detected_type,
        "width": width,
        "height": height,
        "size_bytes": version.size_bytes,
    }
    return version, facts


async def _event(session: AsyncSession, ctx: OrgContext, row: ListingUpdate, event: str) -> None:
    body = {
        "kind": row.kind,
        "status": row.status,
        "attempts": row.attempts,
        "routine": row.routine,
        "reason": row.reason,
        "rule": RULE,
    }
    await audit.record(session, ctx, event, "listing_update", row.id, body)
    await outbox.emit(session, ctx, event, "listing_update", row.id, body, brand_id=row.brand_id)


# An offer in these states is on the listing or on its way there; a failed one is not.
_OFFER_HELD: Final = ("queued", "awaiting_approval", "live", "unknown")


async def _refuse_same_offer(
    session: AsyncSession,
    account_id: UUID,
    content: dict[str, Any],
    starts_on: date | None,
    ends_on: date | None,
) -> None:
    """The same offer (same text, same days) twice would show twice on Google: 409
    ``duplicate_offer``. A lock per account makes two presses at once see each other."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"listing-offer:{account_id}"},
    )
    held = await session.scalars(
        select(ListingUpdate).where(
            ListingUpdate.integration_account_id == account_id,
            ListingUpdate.kind == "offer",
            ListingUpdate.starts_on == starts_on,
            ListingUpdate.ends_on == ends_on,
            ListingUpdate.status.in_(_OFFER_HELD),
        )
    )
    if any(row.content == content for row in held):
        raise ProblemError(
            409,
            "duplicate_offer",
            "this offer, with the same text and days, is already live or on its way to the listing",
        )


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    account_id: UUID,
    change: Change,
    idempotency_key: str,
) -> Requested:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person asks for a change to the listing")
    today = await licences.today(session, brand_id)
    existing = await session.scalar(
        select(ListingUpdate).where(ListingUpdate.idempotency_key == idempotency_key)
    )
    if existing is not None:
        same = (existing.brand_id, existing.integration_account_id, existing.kind) == (
            brand_id,
            account_id,
            change.kind,
        )
        if not same:
            raise ProblemError(409, "idempotency_conflict", "this key was used for another change")
        return Requested(existing, created=False)
    content, starts_on, ends_on = checked(change, today)
    account = await session.get(IntegrationAccount, account_id)
    if account is None or account.brand_id != brand_id:
        raise not_found("integration account")
    if account.status != "connected":
        raise ProblemError(
            409,
            "integration_not_connected",
            f"the {account.display_name} account is {account.status}: reconnect it first",
        )
    action = ACTIONS[change.kind]
    if action not in integrations.connector_for(account.platform).profile.actions:
        raise _bad(f"{account.platform} cannot change a business listing", "listing_not_supported")
    if change.kind == "offer":
        await _refuse_same_offer(session, account.id, content, starts_on, ends_on)
    version = None
    if isinstance(change, PhotoIn):
        version, facts = await _photo(session, brand_id, change, today)
        content = {**content, **facts}
    row = ListingUpdate(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        integration_account_id=account.id,
        channel=account.channel,
        kind=change.kind,
        content=content,
        starts_on=starts_on,
        ends_on=ends_on,
        asset_version_id=None if version is None else version.id,
        routine=routine(change.kind),
        status="queued",
        idempotency_key=idempotency_key,
        attempts=0,
        data_realm=account.data_realm,
        requested_by=ctx.user_id,
    )
    session.add(row)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "idempotency_conflict", "this key is in use") from None
    await _event(session, ctx, row, "listing.update.requested")
    return Requested(row, created=True)


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    kind: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[ListingUpdate]:
    q = select(ListingUpdate).where(ListingUpdate.brand_id == brand_id)
    if kind is not None:
        q = q.where(ListingUpdate.kind == kind)
    if status is not None:
        q = q.where(ListingUpdate.status == status)
    return list(
        await session.scalars(
            q.order_by(ListingUpdate.created_at.desc(), ListingUpdate.id.desc()).limit(limit)
        )
    )


async def get(session: AsyncSession, brand_id: UUID, update_id: UUID) -> ListingUpdate:
    row = await session.get(ListingUpdate, update_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("listing update")
    return row


# --- sending (the listing update workflow) ---------------------------------------------------


async def _set(
    session: AsyncSession, ctx: OrgContext, row: ListingUpdate, status: str, reason: str | None
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    await _event(session, ctx, row, f"listing.update.{status}")


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    if asked.decision == "allow":
        return "ready", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


def payload(row: ListingUpdate, account: IntegrationAccount) -> dict[str, Any]:
    """What the gateway decides on and the connector sends: the kept content, nothing else."""
    out: dict[str, Any] = {"update_id": str(row.id), "kind": row.kind, **row.content}
    if row.starts_on is not None:
        out["starts_on"] = row.starts_on.isoformat()
    if row.ends_on is not None:
        out["ends_on"] = row.ends_on.isoformat()
    return out


async def _gateway_request(
    session: AsyncSession, row: ListingUpdate, account: IntegrationAccount
) -> ActionRequest | ProblemError:
    if row.action_request_id is not None:
        current = await session.get(ActionRequest, row.action_request_id)
        used = await session.scalar(
            select(ActionExecution.id).where(
                ActionExecution.action_request_id == row.action_request_id
            )
        )
        if current is not None and used is None:
            return current
    try:
        person = await iam.context_for(session, row.organization_id, row.requested_by)
    except ProblemError:
        return ProblemError(409, "requester_gone", "the person who asked is no longer a member")
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=ACTIONS[row.kind],
            department=DEPARTMENT,
            idempotency_key=attempt_key(row, row.attempts + 1),
            payload=payload(row, account),
            channel=row.channel,
            target_ref={
                "listing_update_id": str(row.id),
                "integration_account_id": str(account.id),
                "platform": account.platform,
            },
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
        routine=row.routine,
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    update_id: UUID,
    limiter: RateLimiter | None = None,
    *,
    steps: bool = False,
) -> Attempt:
    """One attempt to send it. With ``steps`` (a ``stepped_session``, as the worker runs
    it) the send is committed as begun before the platform is called, so a worker that
    dies mid-send is never taken for one that never tried (t5-02)."""
    row = await session.get(ListingUpdate, update_id, with_for_update=True)
    if row is None:
        return Attempt("missing", final=True)
    if row.status in FINAL or (row.status == "unknown" and row.attempts >= MAX_ATTEMPTS):
        return Attempt(row.status, final=True)
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    if row.status == "awaiting_approval" and row.action_request_id is not None:
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None  # noqa: S101 (FK)
        state, _ = await _approval(session, asked)
        if state == "waiting":
            return Attempt(row.status)
        if state != "ready":
            await _set(session, ctx, row, "failed", f"The approval was {state}.")
            return Attempt(row.status, final=True)
    if account.status != "connected":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The {account.display_name} account is {account.status}: reconnect it, then ask "
            "again.",
        )
        return Attempt(row.status, final=True)
    asked_now = await _gateway_request(session, row, account)
    if isinstance(asked_now, ProblemError):
        await _set(session, ctx, row, "failed", asked_now.title)
        return Attempt(row.status, final=True)
    if asked_now.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked_now.reasons)
        await _set(session, ctx, row, "failed", f"Your controls stopped it: {reasons}")
        return Attempt(row.status, final=True)
    state, approval = await _approval(session, asked_now)
    if state == "waiting":
        if row.status != "awaiting_approval":
            await _set(session, ctx, row, "awaiting_approval", None)
        return Attempt(row.status)
    if state != "ready":
        await _set(session, ctx, row, "failed", f"The approval was {state}.")
        return Attempt(row.status, final=True)
    token = execution.issue(tokens.key, ctx, asked_now, tokens.ttl_seconds, approval)
    try:
        done = await worker.execute(
            session,
            ctx,
            store,
            tokens,
            token,
            limiter,
            account_id=account.id,
            reconcile=row.status == "unknown",
            steps=steps,
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return Attempt(row.status, retry_after_seconds=max(wait, 1.0))
        await _set(session, ctx, row, "failed", problem.title)
        return Attempt(row.status, final=True)
    executed = done.execution
    row.attempts += 1
    if done.unchecked:
        # Never sent again by itself: a person checks the listing first.
        row.attempts = max(row.attempts, MAX_ATTEMPTS)
        await _set(session, ctx, row, "unknown", worker.UNCHECKED)
        return Attempt(row.status, final=True)
    if executed.status == "succeeded" and executed.verified:
        row.external_id = executed.platform_ref
        row.verified_at = datetime.now(UTC)
        await _set(session, ctx, row, "live", None)
        return Attempt(row.status, final=True)
    if executed.status == "failed":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"Google refused it: {executed.error or 'no reason given'}",
        )
        return Attempt(row.status, final=True)
    reason = (
        "Sent, but the listing read back did not show it."
        if executed.status == "succeeded"
        else f"Outcome unknown: {executed.error or 'no answer'}."
    )
    await _set(session, ctx, row, "unknown", reason)
    final = row.attempts >= MAX_ATTEMPTS
    return Attempt(row.status, None if final else RATE_LIMIT_FLOOR, final)


async def gave_up(session: AsyncSession, ctx: OrgContext, update_id: UUID) -> Attempt:
    """Its workflow stopped trying after a long outage (t5-01): the change ends, held as
    unknown when it may have gone, else failed, so it is never left "in progress"."""
    row = await session.get(ListingUpdate, update_id, with_for_update=True)
    if row is None:
        return Attempt("missing", final=True)
    if row.status in FINAL or (row.status == "unknown" and row.attempts >= MAX_ATTEMPTS):
        return Attempt(row.status, final=True)
    if await worker.may_have_gone(session, row.action_request_id):
        row.attempts = max(row.attempts, MAX_ATTEMPTS)
        await _set(session, ctx, row, "unknown", worker.GAVE_UP_UNKNOWN)
    else:
        await _set(session, ctx, row, "failed", worker.GAVE_UP)
    return Attempt(row.status, final=True)


async def check(session: AsyncSession, update_id: UUID) -> Attempt:
    row = await session.get(ListingUpdate, update_id)
    if row is None:
        return Attempt("missing", final=True)
    final = row.status in FINAL or (row.status == "unknown" and row.attempts >= MAX_ATTEMPTS)
    return Attempt(row.status, final=final)
