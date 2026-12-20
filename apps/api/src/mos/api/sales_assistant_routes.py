"""The WhatsApp sales assistant: whether a brand has it on, and what it did with each
customer message. Reading needs ``brand.read``; turning it on or off needs
``actions.execute``, like sending a reply. Nothing here sends anything: what the assistant
may send without a person is the brand's autonomy level for WhatsApp replies."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import sales_assistant
from mos.community.assistant_models import ANSWER_STATUSES, HANDOFF_CODES
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["conversations"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
AnswerStatus = Literal[ANSWER_STATUSES]  # type: ignore[valid-type]
HandoffCode = Literal[HANDOFF_CODES]  # type: ignore[valid-type]


class SalesAssistantOut(BaseModel):
    enabled: bool
    ready: bool = Field(
        description="The assistant passed its evaluation; it cannot be turned on before."
    )
    products: int = Field(description="Active products in the catalog it answers from.")
    level: int = Field(description="The brand's autonomy level for WhatsApp replies (1 to 5).")
    sends_alone: bool = Field(
        description="At this level a routine answer goes out without a person."
    )
    waiting: int = Field(description="Messages it is reading now.")
    changed_by: UUID | None
    changed_at: datetime | None


class SalesAssistantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class SalesAssistantAnswerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    comment_id: UUID
    status: AnswerStatus
    answer: str | None = Field(description="The assistant's words, sent or not.")
    intent: str | None
    confidence: str | None
    product_refs: list[str] = Field(description="SKUs of the products the answer rests on.")
    handoff_code: HandoffCode | None
    reason: str | None = Field(description="Why a person answers, or why nothing was done.")
    agent_ref: str | None
    reply_id: UUID | None = Field(description="The reply asked of the Action Gateway, if any.")
    data_realm: str
    created_at: datetime
    finished_at: datetime | None


async def _out(session: Any, brand_id: UUID, state: sales_assistant.State) -> SalesAssistantOut:
    return SalesAssistantOut(
        enabled=state.enabled,
        ready=state.ready,
        products=state.products,
        level=state.level,
        sends_alone=state.sends_alone,
        waiting=await sales_assistant.waiting(session, brand_id),
        changed_by=state.changed_by,
        changed_at=state.changed_at,
    )


@router.get("/brands/{brand_id}/whatsapp-assistant", response_model=SalesAssistantOut)
async def get_sales_assistant(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await _out(session, s.brand_id, await sales_assistant.state(session, s.brand_id))


@router.put("/brands/{brand_id}/whatsapp-assistant", response_model=SalesAssistantOut)
async def set_sales_assistant(body: SalesAssistantIn, s: Manage, maker: Maker) -> Any:
    """Turn the assistant on or off. Refused while it has not passed its evaluation
    (``assistant_not_ready``) or the catalog is empty (``no_products``)."""
    async with tenant_session(s.ctx, maker) as session:
        state = await sales_assistant.set_enabled(session, s.ctx, s.brand_id, body.enabled)
        return await _out(session, s.brand_id, state)


@router.get(
    "/brands/{brand_id}/whatsapp-assistant/answers",
    response_model=list[SalesAssistantAnswerOut],
)
async def list_sales_assistant_answers(
    s: Read, maker: Maker, comment_id: Annotated[UUID | None, Query()] = None
) -> Any:
    """What the assistant did with each message, newest first (at most 200)."""
    async with tenant_session(s.ctx, maker) as session:
        return await sales_assistant.listed(session, s.brand_id, comment_id=comment_id)
