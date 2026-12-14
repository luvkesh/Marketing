"""The community inbox (backlog 5.6.1, part 1): comments people left on the brand's posts,
read by the accounts' syncs. Reading needs ``brand.read``; marking a comment handled,
dismissed or escalated needs ``actions.execute``, the permission ``community.reply`` will
need. Nothing here says anything at a platform."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import service as community
from mos.community.models import CATEGORIES, CATEGORIZED_BY, STATUSES
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["community"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Respond = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Status = Literal[STATUSES]  # type: ignore[valid-type]
Category = Literal[CATEGORIES]  # type: ignore[valid-type]
CategorizedBy = Literal[CATEGORIZED_BY]  # type: ignore[valid-type]


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    integration_account_id: UUID
    channel: str
    post_ref: str = Field(description="The platform's id for the post the comment is on.")
    publication_id: UUID | None = Field(description="Our publication of that post, if any.")
    platform_comment_id: str
    parent_ref: str | None = Field(description="Set for a reply to another comment.")
    author_name: str
    text: str
    commented_at: datetime
    sync_run_id: UUID = Field(description="The stored platform response it was read from.")
    data_realm: str
    category: Category | None
    categorized_by: CategorizedBy | None
    escalated_because: str | None = Field(
        description="The rule and the words that sent it to a person, if a rule did."
    )
    status: Status
    note: str | None
    decided_by: UUID | None
    decided_at: datetime | None


class CommentsWaitingOut(BaseModel):
    new: int
    escalated: int


class CommentDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Status
    category: Category | None = None
    note: str | None = Field(None, max_length=1000)


@router.get("/brands/{brand_id}/comments", response_model=list[CommentOut])
async def list_comments(
    s: Read,
    maker: Maker,
    status: Annotated[Status | None, Query()] = None,
    publication_id: UUID | None = None,
) -> Any:
    """Escalated first, then new, then the rest; newest first within each (at most 200)."""
    async with tenant_session(s.ctx, maker) as session:
        return await community.listed(
            session, s.brand_id, status=status, publication_id=publication_id
        )


@router.get("/brands/{brand_id}/comments/waiting", response_model=CommentsWaitingOut)
async def comments_waiting(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return CommentsWaitingOut(**await community.waiting(session, s.brand_id))


@router.get("/brands/{brand_id}/comments/{comment_id}", response_model=CommentOut)
async def get_comment(comment_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await community.get(session, s.brand_id, comment_id)


@router.post("/brands/{brand_id}/comments/{comment_id}/decision", response_model=CommentOut)
async def decide_comment(
    comment_id: UUID, body: CommentDecisionIn, s: Respond, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await community.decide(
            session,
            s.ctx,
            s.brand_id,
            comment_id,
            status=body.status,
            category=body.category,
            note=body.note,
        )
