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
from mos.listing import upkeep as listing_upkeep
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


def _out(row: Any) -> ListingUpdateOut | None:
    return None if row is None else ListingUpdateOut.model_validate(row)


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
    once the listing read back shows it. 409 ``duplicate_offer``: the same offer (text and
    days) is already live or on its way."""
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


class CheckOut(BaseModel):
    key: Literal["nothing_posted", "offer_ending", "special_day", "no_new_photo"]
    fix: Kind = Field(description="The kind of change that settles it.")
    facts: dict[str, Any] = Field(description="A day, a name or a count for the page's words.")


class ListingUpkeepOut(BaseModel):
    integration_account_id: UUID
    account_name: str
    platform: str
    data_realm: str
    rule: str
    running_offers: list[ListingUpdateOut]
    last_post: ListingUpdateOut | None
    hours: ListingUpdateOut | None = Field(description="The week's hours last set from here.")
    special_days: list[ListingUpdateOut] = Field(description="Special days still ahead.")
    last_photo: ListingUpdateOut | None
    in_progress: int = Field(description="Changes asked for and not live yet.")
    checks: list[CheckOut]


@router.get("/listing-upkeep", response_model=list[ListingUpkeepOut])
async def listing_upkeep_now(s: Read, maker: Maker) -> Any:
    """Per connected business listing: what this app set and saw confirmed, and what needs
    attention next (``listing_upkeep@1``, in code). Changes made in Google's own app are
    not read back yet."""
    async with tenant_session(s.ctx, maker) as session:
        found = await listing_upkeep.upkeep(session, s.brand_id)
        return [
            ListingUpkeepOut(
                integration_account_id=u.account.id,
                account_name=u.account.display_name,
                platform=u.account.platform,
                data_realm=u.account.data_realm,
                rule=listing_upkeep.RULE,
                running_offers=[ListingUpdateOut.model_validate(r) for r in u.running_offers],
                last_post=_out(u.last_post),
                hours=_out(u.hours),
                special_days=[ListingUpdateOut.model_validate(r) for r in u.special_days],
                last_photo=_out(u.last_photo),
                in_progress=u.in_progress,
                checks=[CheckOut(key=c.key, fix=c.fix, facts=c.facts) for c in u.checks],
            )
            for u in found
        ]
