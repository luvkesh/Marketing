"""A person's own notices from the product (``mos.notices``, backlog I.1.4): the WhatsApp
number they gave for their daily approval digest. Every route acts on the signed-in person's
own number only; nobody reads or sets another person's. The number is answered masked."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.notices import api as notices
from mos.scheduled_tasks import api as scheduled

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["notices"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]


class NoticeChannelsOut(BaseModel):
    email_available: bool = Field(description="Whether this deployment can send email notices.")
    whatsapp_available: bool = Field(
        description="Whether this deployment has its own WhatsApp number for notices."
    )
    whatsapp_number: str | None = Field(
        description="The caller's own number, masked; null when they gave none."
    )
    whatsapp_consented_at: datetime | None


class NoticePhoneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str = Field(min_length=8, max_length=30, description="With its country code.")
    consent: bool = Field(description="The person's yes to WhatsApp messages on this number.")


def _out(row: notices.NoticePhone | None) -> NoticeChannelsOut:
    return NoticeChannelsOut(
        email_available=scheduled.can_send_notices("email"),
        whatsapp_available=scheduled.can_send_notices("whatsapp"),
        whatsapp_number=notices.masked(row.phone) if row is not None else None,
        whatsapp_consented_at=row.consented_at if row is not None else None,
    )


@router.get("/my-notice-channels", response_model=NoticeChannelsOut)
async def my_channels(s: Read, maker: Maker) -> NoticeChannelsOut:
    async with tenant_session(s.ctx, maker) as session:
        return _out(await notices.mine(session, s.ctx))


@router.put("/my-notice-channels/whatsapp", response_model=NoticeChannelsOut)
async def set_my_number(s: Read, maker: Maker, body: NoticePhoneIn) -> NoticeChannelsOut:
    async with tenant_session(s.ctx, maker) as session:
        return _out(await notices.save(session, s.ctx, body.phone, consent=body.consent))


@router.delete("/my-notice-channels/whatsapp", status_code=204)
async def remove_my_number(s: Read, maker: Maker) -> Response:
    """Removes the caller's number; their WhatsApp digests stop (each run is skipped)."""
    async with tenant_session(s.ctx, maker) as session:
        await notices.remove(session, s.ctx)
    return Response(status_code=204)
