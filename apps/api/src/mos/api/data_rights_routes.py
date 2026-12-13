"""Exporting an organization's data (backlog 1.7.2). Owners only, with MFA step-up."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel

from mos.api.deps import CurrentPrincipal, Maker, RecentSignIn, Store, require
from mos.core.db import OrgContext, tenant_session
from mos.data_rights import exports
from mos.data_rights.models import DataExport

router = APIRouter(prefix="/api/v1", tags=["data rights"])

Exporter = Annotated[OrgContext, Depends(require("org.export"))]


class DataExportOut(BaseModel):
    id: UUID
    status: exports.ExportStatus
    requested_by_email: str
    created_at: datetime
    finished_at: datetime | None
    expires_at: datetime | None
    size_bytes: int | None
    sha256: str | None
    # Rows per table, once ready.
    tables: dict[str, int]
    error: str | None


class DownloadLink(BaseModel):
    url: str
    expires_in_seconds: int


def _out(export: DataExport, email: str, now: datetime) -> DataExportOut:
    return DataExportOut(
        id=export.id,
        status=exports.status_now(export, now),
        requested_by_email=email,
        created_at=export.created_at,
        finished_at=export.finished_at,
        expires_at=export.expires_at,
        size_bytes=export.size_bytes,
        sha256=export.sha256,
        tables={k: int(v) for k, v in export.tables.items()},
        error=export.error,
    )


@router.get("/orgs/{org_id}/exports", response_model=list[DataExportOut])
async def list_exports(ctx: Exporter, maker: Maker) -> list[DataExportOut]:
    now = datetime.now(UTC)
    async with tenant_session(ctx, maker) as session:
        views = await exports.list_exports(session, ctx)
        return [_out(v.export, v.requested_by_email, now) for v in views]


@router.post(
    "/orgs/{org_id}/exports", response_model=DataExportOut, status_code=status.HTTP_202_ACCEPTED
)
async def request_export(
    ctx: Exporter, maker: Maker, principal: CurrentPrincipal, sign_in: RecentSignIn
) -> DataExportOut:
    """Queues an export of everything the organization holds; the worker builds it."""
    async with tenant_session(ctx, maker) as session:
        export = await exports.request_export(session, ctx)
        # Everything the organization holds leaves the system: a recent second factor.
        sign_in.require("org.export")
        await session.refresh(export)
        return _out(export, principal.email, datetime.now(UTC))


@router.post("/orgs/{org_id}/exports/{export_id}/download", response_model=DownloadLink)
async def download_export(
    export_id: UUID, ctx: Exporter, maker: Maker, store: Store, response: Response
) -> DownloadLink:
    """A short-lived link to the file; each one is audited. POST, because it is recorded."""
    response.headers["Cache-Control"] = "no-store"
    async with tenant_session(ctx, maker) as session:
        url = await exports.download_url(session, ctx, store, export_id, datetime.now(UTC))
    return DownloadLink(url=url, expires_in_seconds=exports.DOWNLOAD_SECONDS)
