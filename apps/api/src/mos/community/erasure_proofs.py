"""Proof copies of erased customers (owner 2026-12-30): when a customer's comments and
messages are erased at their request, a copy of everything erased is kept as one JSON file
for a year, for proof, and only the organization's owners (Super Admins, ``org.export``) can
download it. Then the file is deleted (the bucket's ``erasure-proofs`` rule, and the
download refuses it after ``KEEP_DAYS`` whatever the bucket does). The short record of the
erase (who, when, how many items; the audit event) is kept for good.

Meta's Platform Terms (3.d, read 2026-12-30) and India's DPDP Act let data be kept after an
erase request only where a law requires it: the owner's lawyer confirms the year."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit.models import AuditEvent
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore

PREFIX: Final = "erasure-proofs"
KEEP_DAYS: Final = 365
ACTION: Final = "community.customer.erased"
DOWNLOAD_SECONDS: Final = 300
MAX_LISTED: Final = 200


def key_for(org_id: UUID, brand_id: UUID) -> str:
    return f"{PREFIX}/{org_id}/{brand_id}/{uuid7()}.json"


async def keep(store: ObjectStore, key: str, copy: dict[str, Any]) -> None:
    """Store the copy once, before the erase commits (the caller deletes it if the erase
    fails, so no copy outlives an erase that did not happen)."""
    data = json.dumps(copy, indent=2, sort_keys=True, default=str).encode()
    await store.put_once(key, data, "application/json")


@dataclass(frozen=True)
class Erasure:
    id: UUID
    at: datetime
    by: UUID | None
    messages: int
    leads: int
    keep_until: datetime | None
    has_copy: bool


def _keep_until(event: AuditEvent) -> datetime | None:
    if not event.data.get("proof_key"):
        return None
    return event.occurred_at + timedelta(days=KEEP_DAYS)


async def erasures(session: AsyncSession, brand_id: UUID) -> list[Erasure]:
    """The brand's erases, newest first: the short record, and whether the copy is still
    downloadable."""
    now = datetime.now(UTC)
    events = await session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.action == ACTION,
            AuditEvent.data["brand_id"].astext == str(brand_id),
        )
        .order_by(AuditEvent.seq.desc())
        .limit(MAX_LISTED)
    )
    out = []
    for e in events:
        until = _keep_until(e)
        out.append(
            Erasure(
                e.id,
                e.occurred_at,
                e.actor_id,
                int(e.data.get("messages", 0)),
                int(e.data.get("leads", 0)),
                until,
                until is not None and until > now,
            )
        )
    return out


async def download(
    session: AsyncSession, store: ObjectStore, brand_id: UUID, erasure_id: UUID
) -> str:
    """A short-lived link to the copy; 410 once its year is over."""
    event = await session.get(AuditEvent, erasure_id)
    if event is None or event.action != ACTION or event.data.get("brand_id") != str(brand_id):
        raise not_found("erasure")
    until = _keep_until(event)
    if until is None:
        raise ProblemError(404, "no_copy", "no copy was kept of this erase")
    if until <= datetime.now(UTC):
        raise ProblemError(410, "copy_deleted", "the copy is kept for a year and is now deleted")
    key = str(event.data["proof_key"])
    if await store.head(key) is None:
        raise ProblemError(410, "copy_deleted", "the copy is no longer stored")
    return await store.presign_download(
        key,
        f"erased-customer-{event.occurred_at:%Y-%m-%d}.json",
        "application/json",
        DOWNLOAD_SECONDS,
    )
