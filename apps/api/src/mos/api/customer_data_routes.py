"""One customer's comments and private messages: export them, or erase them at the
customer's request (``mos.community.customer_data``). People's details: for owners and
admins (``contacts.export``); erasing also needs a recent sign-in with a second step, and
cannot be undone. Audit events carry counts only."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, RecentSignIn, brand_scope
from mos.community import customer_data
from mos.core.db import tenant_session
from mos.leads import api as leads_api

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["community"])
People = Annotated[BrandScope, Depends(brand_scope("contacts.export"))]


class WrittenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    channel: str
    text: str
    at: datetime
    status: str


class AnsweredOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    to: UUID = Field(description="The customer's comment or message it answered.")
    text: str
    at: datetime
    status: str
    sent_by: Literal["person", "ai"]
    who: str


class CustomerExportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    account_name: str
    platform: str
    name: str
    made_at: datetime
    written: list[WrittenOut] = Field(description="Their comments and messages, oldest first.")
    replies: list[AnsweredOut] = Field(description="The brand's replies to them.")


@router.get("/comments/{comment_id}/customer", response_model=CustomerExportOut)
async def export_customer(s: People, maker: Maker, comment_id: UUID) -> Any:
    """Everything kept from and to the person who wrote this comment or message, on its
    account: their words and the brand's replies, with who sent each. Audited
    (``community.customer.exported``, counts only)."""
    async with tenant_session(s.ctx, maker) as session:
        found = await customer_data.export(session, s.ctx, s.brand_id, comment_id)
    return CustomerExportOut.model_validate(found)


class EraseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal["erase"] = Field(description='Type "erase": it cannot be undone.')


class ErasedOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    messages: int = Field(description="Their comments and messages whose words were deleted.")
    replies: int = Field(description="The brand's replies to them whose words were deleted.")
    stopped: int = Field(description="Replies to them that had not gone and now never go.")
    leads: int = Field(description="Their leads in Lead Hunter whose details were erased.")


@router.post("/comments/{comment_id}/customer/erase", response_model=ErasedOut)
async def erase_customer(
    s: People, maker: Maker, sign_in: RecentSignIn, comment_id: UUID, body: EraseIn
) -> Any:
    """Erase the words and name of the person who wrote this comment or message, on its
    account, from every row the Inbox, First Hello, the sales assistant and Lead Hunter keep,
    and stop any reply to them that has not gone. The rows stay, empty, so reading the same
    messages again brings nothing back. Audited (``community.customer.erased``, counts only)."""
    sign_in.require("community.customer_erase")
    async with tenant_session(s.ctx, maker) as session:
        # Lead Hunter's copy of the person first, while author_ref still names them.
        who = await customer_data.person(session, s.brand_id, comment_id)
        leads = 0
        for channel in who.channels:
            leads += await leads_api.erase_person(
                session, s.ctx, s.brand_id, channel=channel, author_ref=who.author_ref
            )
        done = await customer_data.erase(session, s.ctx, s.brand_id, comment_id, leads=leads)
    return ErasedOut.model_validate(done)
