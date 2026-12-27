"""Exporting everything an organization holds (backlog 1.7.2, SECURITY_AND_GOVERNANCE.md §5).

An owner asks (MFA step-up, checked by the route); the request is queued and an outbox event
starts the ``DataExport`` workflow, whose activity builds one ZIP:

- ``manifest.json``: format version, organization, when it was made, rows per table, and
  what is left out;
- ``data/<table>.jsonl``: every row of every table that holds the organization's data
  (found in the database catalog, so a new table is exported without changes here), one
  JSON object per line;
- ``data/people.jsonl``: id, email and name of everyone who is or was a member.

Left out: sealed platform sign-ins and the hashes of single-use secrets (they are useless
outside this system and must not leave it), search embeddings and indexes (derived from
documents), and
uploaded files themselves (their rows, with storage keys, are included). The file is kept in
object storage for 7 days; each download is a short-lived link, audited.
"""

import hashlib
import io
import json
import zipfile
from base64 import b64encode
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.data_rights.models import DataExport
from mos.iam.models import AppUser, Membership
from mos.outbox import service as outbox
from mos.plans import features

FORMAT_VERSION = 1
VALID_FOR = timedelta(days=7)
DOWNLOAD_SECONDS = 300
# Kept in memory while it is built; larger organizations wait for a streamed version.
MAX_BYTES = 256 * 1024 * 1024
# An export still queued this long after it was asked for, or running this long since it
# last moved, is taken as lost (the worker or the event that starts it is down): the owner
# is told and may ask again, which stops it.
QUEUED_STALE_AFTER = timedelta(minutes=30)
RUNNING_STALE_AFTER = timedelta(hours=3)
STALLED_ERROR = "It took too long, so it was stopped. A new export was asked for."
# The bucket deletes everything under this prefix after VALID_FOR (infra/terraform).
PREFIX = "exports"
WITHHELD_COLUMNS = frozenset(
    {
        # Sealed platform sign-ins (ADR-021).
        "ciphertext",
        "wrapped_key",
        "nonce",
        # Hashes of single-use secrets and a PKCE verifier.
        "token_hash",
        "state_hash",
        "code_verifier",
        # Search indexes, derived from the documents.
        "embedding",
        "search_vector",
    }
)
NOT_INCLUDED = (
    "sealed platform sign-ins and hashes of single-use secrets",
    "search embeddings and indexes (derived from the documents)",
    "uploaded files themselves (their rows, with storage keys, are included)",
)


class ExportTooLargeError(Exception):
    """The organization's data does not fit this version's in-memory export."""


ExportStatus = Literal["queued", "running", "ready", "failed", "expired"]


def status_now(export: DataExport, now: datetime) -> ExportStatus:
    """As stored, except that a ready export past its time is expired (its file is gone)."""
    if export.status == "ready" and export.expires_at is not None and export.expires_at <= now:
        return "expired"
    # The table's check constraint allows only the stored four.
    return cast(ExportStatus, export.status)


def is_stalled(export: DataExport, now: datetime) -> bool:
    """Queued or running far longer than an export takes (see QUEUED_STALE_AFTER)."""
    if export.status == "queued":
        return now - export.created_at > QUEUED_STALE_AFTER
    if export.status == "running":
        return now - export.updated_at > RUNNING_STALE_AFTER
    return False


async def request_export(session: AsyncSession, ctx: OrgContext) -> DataExport:
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people can ask for an export")
    # Owner decision 2026-12-20: a new export is a Scale feature; earlier ones stay downloadable.
    await features.require(session, ctx.org_id, "team_tools")
    running = await session.scalar(
        select(DataExport)
        .where(
            DataExport.organization_id == ctx.org_id,
            DataExport.status.in_(("queued", "running")),
        )
        .with_for_update()
    )
    if running is not None:
        now = await session.scalar(select(sa.func.now()))
        if now is None or not is_stalled(running, now):
            raise ProblemError(409, "export_in_progress", "an export is already being made")
        # A lost export no longer blocks a new one; a worker that picks it up late finds it
        # failed and leaves it.
        running.status, running.error, running.finished_at = "failed", STALLED_ERROR, now
        await session.flush()
        await audit.record(
            session,
            ctx,
            "data_export.failed",
            "data_export",
            running.id,
            {"error": STALLED_ERROR, "stalled": True},
        )
    export = DataExport(
        organization_id=ctx.org_id, requested_by=ctx.user_id, status="queued", tables={}
    )
    session.add(export)
    try:
        await session.flush()
    except IntegrityError:
        raise ProblemError(409, "export_in_progress", "an export is already being made") from None
    await audit.record(session, ctx, "data_export.requested", "data_export", export.id, {})
    await outbox.emit(session, ctx, "data_export.requested", "data_export", export.id, {})
    return export


@dataclass(frozen=True)
class ExportView:
    export: DataExport
    requested_by_email: str
    # The name the person gave themselves (Preferences, "Your name"), if any.
    requested_by_name: str | None = None


async def requester_name(session: AsyncSession, ctx: OrgContext) -> str | None:
    """The name the signed-in person gave themselves (Preferences, "Your name"), if any."""
    name: str | None = await session.scalar(select(AppUser.name).where(AppUser.id == ctx.user_id))
    return name


async def list_exports(session: AsyncSession, ctx: OrgContext, limit: int = 20) -> list[ExportView]:
    rows = (
        await session.execute(
            select(DataExport, AppUser.email, AppUser.name)
            .join(AppUser, AppUser.id == DataExport.requested_by)
            .where(DataExport.organization_id == ctx.org_id)
            .order_by(DataExport.created_at.desc(), DataExport.id.desc())
            .limit(limit)
        )
    ).all()
    return [ExportView(export, email, name) for export, email, name in rows]


async def download_url(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, export_id: UUID, now: datetime
) -> str:
    export = await session.get(DataExport, export_id)
    if export is None or export.organization_id != ctx.org_id:
        raise not_found("export")
    state = status_now(export, now)
    if state == "expired":
        raise ProblemError(409, "export_expired", "this export has expired; make a new one")
    if state != "ready" or export.storage_key is None:
        raise ProblemError(409, "export_not_ready", "this export is not ready")
    filename = f"export-{export.created_at.date().isoformat()}-{export.id}.zip"
    url = await store.presign_download(
        export.storage_key, filename, "application/zip", DOWNLOAD_SECONDS
    )
    await audit.record(
        session, ctx, "data_export.downloaded", "data_export", export.id, {"sha256": export.sha256}
    )
    return url


# --- the worker ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Built:
    status: str
    tables: dict[str, int]


def _jsonable(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes | memoryview):
        return b64encode(bytes(value)).decode()
    return str(value)


def _line(row: dict[str, Any]) -> bytes:
    return json.dumps(row, default=_jsonable, ensure_ascii=False, sort_keys=True).encode() + b"\n"


async def tenant_tables(session: AsyncSession) -> list[str]:
    """Tables that hold an organization's rows: every table with an ``organization_id``
    (partitions are read through their parent), plus ``organization`` itself."""
    found = await session.scalars(
        text(
            "SELECT c.relname FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "JOIN pg_attribute a ON a.attrelid = c.oid "
            "WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p') "
            "AND NOT c.relispartition AND a.attname = 'organization_id' AND NOT a.attisdropped "
            "AND has_table_privilege(c.oid, 'SELECT') "
            "ORDER BY c.relname"
        )
    )
    return ["organization", *found]


async def _columns(session: AsyncSession, table: str) -> list[str]:
    found = await session.scalars(
        text(
            "SELECT attname FROM pg_attribute "
            "WHERE attrelid = to_regclass(:table) AND attnum > 0 AND NOT attisdropped "
            "ORDER BY attnum"
        ),
        {"table": table},
    )
    return [c for c in found if c not in WITHHELD_COLUMNS]


async def _write_table(
    session: AsyncSession, bundle: zipfile.ZipFile, table: str, org_id: UUID
) -> int:
    columns = await _columns(session, table)
    rows = sa.table(table, *(sa.column(c) for c in columns))
    owner = rows.c.id if table == "organization" else rows.c.organization_id
    count = 0
    with bundle.open(f"data/{table}.jsonl", "w") as out:
        result = await session.stream(select(rows).where(owner == org_id))
        async for row in result.mappings():
            out.write(_line(dict(row)))
            count += 1
    return count


async def _write_people(session: AsyncSession, bundle: zipfile.ZipFile, org_id: UUID) -> int:
    people = (
        await session.execute(
            select(AppUser.id, AppUser.email, AppUser.name)
            .join(Membership, Membership.user_id == AppUser.id)
            .where(Membership.organization_id == org_id)
            .order_by(AppUser.email)
        )
    ).all()
    with bundle.open("data/people.jsonl", "w") as out:
        for person in people:
            out.write(_line({"id": person.id, "email": person.email, "name": person.name}))
    return len(people)


async def _claim(
    maker: async_sessionmaker[AsyncSession], ctx: OrgContext, export_id: UUID
) -> DataExport | None:
    async with tenant_session(ctx, maker) as session:
        export = await session.get(DataExport, export_id, with_for_update=True)
        if export is None or export.status in ("ready", "failed"):
            return export
        export.status = "running"
        await session.flush()
        return export


async def build(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    org_id: UUID,
    export_id: UUID,
    now: datetime,
) -> Built:
    """Builds the export once; a retry after it is ready or failed changes nothing."""
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    claimed = await _claim(maker, ctx, export_id)
    if claimed is None:
        raise ValueError(f"no export {export_id} in organization {org_id}")
    if claimed.status != "running":
        return Built(claimed.status, dict(claimed.tables))

    buffer = io.BytesIO()
    counts: dict[str, int] = {}
    async with tenant_session(ctx, maker) as session:
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
            for table in await tenant_tables(session):
                counts[table] = await _write_table(session, bundle, table, org_id)
                if buffer.tell() > MAX_BYTES:
                    raise ExportTooLargeError(f"larger than {MAX_BYTES // (1024 * 1024)} MB")
            counts["people"] = await _write_people(session, bundle, org_id)
            manifest = {
                "format_version": FORMAT_VERSION,
                "organization_id": str(org_id),
                "export_id": str(export_id),
                "generated_at": now.isoformat(),
                "tables": counts,
                "withheld_columns": sorted(WITHHELD_COLUMNS),
                "not_included": list(NOT_INCLUDED),
            }
            bundle.writestr("manifest.json", json.dumps(manifest, indent=2, sort_keys=True))
    data = buffer.getvalue()
    if len(data) > MAX_BYTES:
        raise ExportTooLargeError(f"larger than {MAX_BYTES // (1024 * 1024)} MB")
    # A new key per attempt: stored objects are never replaced, and a retry after a crash
    # leaves only an orphan the bucket deletes with the rest.
    key = f"{PREFIX}/{org_id}/{export_id}/{uuid7()}.zip"
    await store.put_once(key, data, "application/zip")

    async with tenant_session(ctx, maker) as session:
        export = await session.get(DataExport, export_id, with_for_update=True)
        if export is None or export.status != "running":
            return Built(export.status if export else "failed", counts)
        export.status = "ready"
        export.storage_key = key
        export.sha256 = hashlib.sha256(data).hexdigest()
        export.size_bytes = len(data)
        export.tables = counts
        export.finished_at = now
        export.expires_at = now + VALID_FOR
        await session.flush()
        await audit.record(
            session,
            ctx,
            "data_export.ready",
            "data_export",
            export.id,
            {"sha256": export.sha256, "size_bytes": export.size_bytes, "tables": counts},
        )
    return Built("ready", counts)


async def fail(
    maker: async_sessionmaker[AsyncSession],
    org_id: UUID,
    export_id: UUID,
    reason: str,
    now: datetime,
) -> None:
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        export = await session.get(DataExport, export_id, with_for_update=True)
        if export is None or export.status in ("ready", "failed"):
            return
        export.status = "failed"
        export.error = reason[:300]
        export.finished_at = now
        await session.flush()
        await audit.record(
            session, ctx, "data_export.failed", "data_export", export.id, {"error": export.error}
        )
