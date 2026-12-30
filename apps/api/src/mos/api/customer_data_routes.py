"""One customer's comments and private messages: export them, or erase them at the
customer's request (``mos.community.customer_data``). People's details: for owners and
admins (``contacts.export``); erasing also needs a recent sign-in with a second step, and
cannot be undone. Audit events carry counts only."""

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, RecentSignIn, Store, brand_scope
from mos.audit import service as audit
from mos.community import customer_data, erasure_proofs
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
    transcripts: int = Field(description="The AI's records of its work on their messages, emptied.")
    runs: int = Field(description="The AI's run results that named their messages, emptied.")


@router.post("/comments/{comment_id}/customer/erase", response_model=ErasedOut)
async def erase_customer(
    s: People,
    maker: Maker,
    store: Store,
    sign_in: RecentSignIn,
    comment_id: UUID,
    body: EraseIn,
) -> Any:
    """Erase the words and name of the person who wrote this comment or message, on its
    account, from every row the Inbox, First Hello, the sales assistant and Lead Hunter keep,
    and stop any reply to them that has not gone. The rows stay, empty, so reading the same
    messages again brings nothing back. Audited (``community.customer.erased``, counts
    only). A copy of everything erased is kept for a year for proof, which only owners can
    download."""
    sign_in.require("community.customer_erase")
    key = erasure_proofs.key_for(s.ctx.org_id, s.brand_id)
    kept = False
    try:
        async with tenant_session(s.ctx, maker) as session:
            # First what Lead Hunter keeps, while author_ref still names them: copied for
            # the proof, then erased; then the proof copy, stored before the erase commits.
            who = await customer_data.person(session, s.brand_id, comment_id)
            records = [
                await leads_api.person_record(
                    session, s.brand_id, channel=channel, author_ref=who.author_ref
                )
                for channel in who.channels
            ]
            copy = {
                "erased_at": datetime.now(UTC).isoformat(),
                "erased_by": str(s.ctx.user_id),
                "keep_until": (
                    datetime.now(UTC) + timedelta(days=erasure_proofs.KEEP_DAYS)
                ).isoformat(),
                "customer": asdict(await customer_data.copy_of(session, s.brand_id, comment_id)),
                "lead_hunter": records,
            }
            await erasure_proofs.keep(store, key, copy)
            kept = True
            leads = 0
            for channel in who.channels:
                leads += await leads_api.erase_person(
                    session, s.ctx, s.brand_id, channel=channel, author_ref=who.author_ref
                )
            done = await customer_data.erase(
                session, s.ctx, s.brand_id, comment_id, leads=leads, proof_key=key
            )
    except BaseException:
        # No copy outlives an erase that did not happen.
        if kept:
            await store.delete(key)
        raise
    return ErasedOut.model_validate(done)


Owners = Annotated[BrandScope, Depends(brand_scope("org.export"))]


class ErasureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    at: datetime
    by: UUID | None
    messages: int
    leads: int
    keep_until: datetime | None = Field(description="When the proof copy is deleted.")
    has_copy: bool = Field(description="Whether the proof copy can still be downloaded.")


class ProofLinkOut(BaseModel):
    url: str = Field(description="A link to the copy, valid for five minutes.")


@router.get("/customer-erasures", response_model=list[ErasureOut])
async def list_erasures(s: Owners, maker: Maker) -> Any:
    """The brand's erased customers, newest first: who erased, when, how many items, and
    whether the year-long proof copy can still be downloaded (owners only). The record of
    each erase is kept for good; it holds no customer words."""
    async with tenant_session(s.ctx, maker) as session:
        found = await erasure_proofs.erasures(session, s.brand_id)
    return [ErasureOut.model_validate(e) for e in found]


@router.post("/customer-erasures/{erasure_id}/copy", response_model=ProofLinkOut)
async def download_erasure_copy(
    s: Owners, maker: Maker, store: Store, sign_in: RecentSignIn, erasure_id: UUID
) -> Any:
    """A short-lived link to an erased customer's proof copy (owners only, recent second
    step). Audited (``community.customer.copy_downloaded``)."""
    sign_in.require("community.customer_copy")
    async with tenant_session(s.ctx, maker) as session:
        url = await erasure_proofs.download(session, store, s.brand_id, erasure_id)
        await audit.record(
            session,
            s.ctx,
            "community.customer.copy_downloaded",
            "audit_event",
            erasure_id,
            {"brand_id": str(s.brand_id)},
        )
    return ProofLinkOut(url=url)
