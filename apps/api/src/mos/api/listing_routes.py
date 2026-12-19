"""Google Business Profile upkeep: changes a person asks to make to the brand's business
listing (an offer or an update post, opening hours, a photo), sent through the Action
Gateway. Reading needs ``brand.read``; asking for a change needs ``actions.execute`` (as
for publishing a post)."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.listing import service as listing
from mos.listing.models import KINDS, STATUSES

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["listing"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Publish = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Kind = Literal[KINDS]  # type: ignore[valid-type]
Status = Literal[STATUSES]  # type: ignore[valid-type]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]


class ListingUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    integration_account_id: UUID = Field(description="The connected Google Business Profile.")
    change: listing.Change
    idempotency_key: IdemKey


class ListingUpdateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    integration_account_id: UUID
    channel: str
    kind: Kind
    content: dict[str, Any] = Field(description="What was asked for, as checked.")
    starts_on: date | None
    ends_on: date | None
    asset_version_id: UUID | None
    routine: bool = Field(description="One special day's hours or a photo from the library.")
    status: Status
    attempts: int
    action_request_id: UUID | None
    external_id: str | None
    verified_at: datetime | None = Field(description="When the listing read back showed it.")
    reason: str | None
    data_realm: str
    requested_by: UUID
    created_at: datetime


@router.post(
    "/listing-updates",
    response_model=ListingUpdateOut,
    status_code=201,
    responses={200: {"model": ListingUpdateOut, "description": "Replay of the same request."}},
)
async def request_listing_update(
    body: ListingUpdateIn, response: Response, s: Publish, maker: Maker
) -> Any:
    """Queue a change to the business listing. The listing update workflow asks the Action
    Gateway as this person and sends it through the connector worker; it is ``live`` only
    once the listing read back shows it."""
    async with tenant_session(s.ctx, maker) as session:
        done = await listing.request(
            session,
            s.ctx,
            s.brand_id,
            body.integration_account_id,
            body.change,
            body.idempotency_key,
        )
        await session.refresh(done.update)
    if not done.created:
        response.status_code = 200
    return done.update


@router.get("/listing-updates", response_model=list[ListingUpdateOut])
async def list_listing_updates(
    s: Read,
    maker: Maker,
    kind: Kind | None = None,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await listing.listed(session, s.brand_id, kind=kind, status=status, limit=limit)


@router.get("/listing-updates/{update_id}", response_model=ListingUpdateOut)
async def get_listing_update(update_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await listing.get(session, s.brand_id, update_id)
