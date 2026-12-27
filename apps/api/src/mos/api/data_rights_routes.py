"""Exporting and deleting an organization's data (backlog 1.7.2). Owners only, with MFA
step-up for anything that lets data leave or go."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field

from mos.api.deps import CurrentPrincipal, Maker, RecentSignIn, Store, require
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import not_found
from mos.data_rights import deletion, exports
from mos.data_rights.models import DataExport, OrgDeletion
from mos.tenancy import service as tenancy
from mos.tenancy.models import Organization

router = APIRouter(prefix="/api/v1", tags=["data rights"])

Exporter = Annotated[OrgContext, Depends(require("org.export"))]
Deleter = Annotated[OrgContext, Depends(require("org.delete"))]
Member = Annotated[OrgContext, Depends(require("org.read"))]


class DataExportOut(BaseModel):
    id: UUID
    status: exports.ExportStatus
    requested_by_email: str
    requested_by_name: str | None = Field(
        default=None,
        description="The name the person gave themselves, if any; else show the email.",
    )
    created_at: datetime
    finished_at: datetime | None
    expires_at: datetime | None
    size_bytes: int | None
    sha256: str | None
    # Rows per table, once ready.
    tables: dict[str, int]
    error: str | None
    stalled: bool = Field(
        default=False,
        description="Queued or running far longer than usual: asking again stops it.",
    )


class DownloadLink(BaseModel):
    url: str
    expires_in_seconds: int


def _out(export: DataExport, email: str, name: str | None, now: datetime) -> DataExportOut:
    return DataExportOut(
        id=export.id,
        status=exports.status_now(export, now),
        requested_by_email=email,
        requested_by_name=name,
        created_at=export.created_at,
        finished_at=export.finished_at,
        expires_at=export.expires_at,
        size_bytes=export.size_bytes,
        sha256=export.sha256,
        tables={k: int(v) for k, v in export.tables.items()},
        error=export.error,
        stalled=exports.is_stalled(export, now),
    )


@router.get("/orgs/{org_id}/exports", response_model=list[DataExportOut])
async def list_exports(ctx: Exporter, maker: Maker) -> list[DataExportOut]:
    now = datetime.now(UTC)
    async with tenant_session(ctx, maker) as session:
        views = await exports.list_exports(session, ctx)
        return [_out(v.export, v.requested_by_email, v.requested_by_name, now) for v in views]


@router.post(
    "/orgs/{org_id}/exports", response_model=DataExportOut, status_code=status.HTTP_202_ACCEPTED
)
async def request_export(
    ctx: Exporter, maker: Maker, principal: CurrentPrincipal, sign_in: RecentSignIn
) -> DataExportOut:
    """Queues an export of everything the organization holds; the worker builds it."""
    # Every brand's data leaves the system: not for someone limited to some brands.
    tenancy.whole_organization(ctx)
    async with tenant_session(ctx, maker) as session:
        export = await exports.request_export(session, ctx)
        # Everything the organization holds leaves the system: a recent second factor.
        sign_in.require("org.export")
        await session.refresh(export)
        name = await exports.requester_name(session, ctx)
        return _out(export, principal.email, name, datetime.now(UTC))


@router.post("/orgs/{org_id}/exports/{export_id}/download", response_model=DownloadLink)
async def download_export(
    export_id: UUID, ctx: Exporter, maker: Maker, store: Store, response: Response
) -> DownloadLink:
    """A short-lived link to the file; each one is audited. POST, because it is recorded."""
    tenancy.whole_organization(ctx)
    response.headers["Cache-Control"] = "no-store"
    async with tenant_session(ctx, maker) as session:
        url = await exports.download_url(session, ctx, store, export_id, datetime.now(UTC))
    return DownloadLink(url=url, expires_in_seconds=exports.DOWNLOAD_SECONDS)


# --- deletion ------------------------------------------------------------------------------


class DeletionIn(BaseModel):
    # The organization's name, typed to confirm.
    confirm_name: str = Field(min_length=1, max_length=200)
    reason: str | None = Field(default=None, max_length=500)


class OrgDeletionOut(BaseModel):
    id: UUID
    status: deletion.DeletionStatus
    requested_by_email: str | None
    requested_by_name: str | None = Field(
        default=None,
        description="The name the person gave themselves, if any; else show the email.",
    )
    reason: str | None
    created_at: datetime
    # When the organization's data is purged, unless an owner cancels first.
    purge_after: datetime


def _deletion_out(row: OrgDeletion, who: tuple[str | None, str | None]) -> OrgDeletionOut:
    return OrgDeletionOut(
        id=row.id,
        status=deletion.status_of(row),
        requested_by_email=who[0],
        requested_by_name=who[1],
        reason=row.reason,
        created_at=row.created_at,
        purge_after=row.purge_after,
    )


@router.get("/orgs/{org_id}/deletion", response_model=OrgDeletionOut | None)
async def get_deletion(ctx: Member, maker: Maker) -> OrgDeletionOut | None:
    """The scheduled deletion, if any: every member sees it, so nobody is surprised."""
    async with tenant_session(ctx, maker) as session:
        row = await deletion.current(session, ctx)
        if row is None:
            return None
        return _deletion_out(row, await deletion.requester(session, row))


@router.post(
    "/orgs/{org_id}/deletion",
    response_model=OrgDeletionOut,
    status_code=status.HTTP_201_CREATED,
)
async def schedule_deletion(
    body: DeletionIn,
    ctx: Deleter,
    maker: Maker,
    sign_in: RecentSignIn,
) -> OrgDeletionOut:
    """Pauses the whole organization now and purges its data after 30 days."""
    # Every brand is paused and purged: not for someone limited to some brands.
    tenancy.whole_organization(ctx)
    async with tenant_session(ctx, maker) as session:
        org = await session.get(Organization, ctx.org_id)
        if org is None:
            raise not_found("organization")
        row = await deletion.schedule(
            session,
            ctx,
            organization_name=org.name,
            confirm_name=body.confirm_name,
            reason=body.reason,
            now=datetime.now(UTC),
        )
        sign_in.require("org.delete")
        await session.refresh(row)
        return _deletion_out(row, await deletion.requester(session, row))


@router.post("/orgs/{org_id}/deletion/cancel", response_model=OrgDeletionOut)
async def cancel_deletion(ctx: Deleter, maker: Maker) -> OrgDeletionOut:
    """Keeps the organization. Its pause stays until someone releases it."""
    tenancy.whole_organization(ctx)
    async with tenant_session(ctx, maker) as session:
        row = await deletion.cancel(session, ctx, datetime.now(UTC))
        await session.refresh(row)
        return _deletion_out(row, await deletion.requester(session, row))
