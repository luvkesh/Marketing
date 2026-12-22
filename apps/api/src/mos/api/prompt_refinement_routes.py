"""Refine my prompt (``mos.creative.prompt_refinements``): the prompt writer rewrites a
person's words from a text box as a clear instruction for the AI that makes a picture, a
video or a post. Reading needs ``brand.read``; asking needs ``creative.write``. Nothing is
made or sent from here: the text box offers the instruction and the person keeps it or not."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.creative import prompt_refinements
from mos.creative.models import PROMPT_PURPOSES, PromptRefinement
from mos.tenancy.models import Brand, Organization

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["creative"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Purpose = Literal[PROMPT_PURPOSES]  # type: ignore[valid-type]


class PromptRefinementIn(BaseModel):
    purpose: Purpose = Field(
        description="What the words are for: a picture, a video, a post, or anything else."
    )
    text: str = Field(min_length=1, max_length=prompt_refinements.MAX_TEXT)
    links: list[Annotated[str, Field(max_length=2_000)]] = Field(
        default_factory=list,
        max_length=prompt_refinements.MAX_LINKS,
        description="Links the person added; given to the writer as text, never opened.",
    )
    pictures: int = Field(default=0, ge=0, le=prompt_refinements.MAX_FILES)
    videos: int = Field(default=0, ge=0, le=prompt_refinements.MAX_FILES)
    max_length: int = Field(
        default=2_000, ge=20, le=4_000, description="The most characters the text box takes."
    )


class PromptRefinementOut(BaseModel):
    id: UUID
    purpose: Purpose
    status: Literal["requested", "working", "done", "failed"]
    prompt: str | None = Field(description="The instruction, once done.")
    said: str | None = Field(description="What the writer made clearer, in a sentence or two.")
    reason: str | None
    created_at: datetime
    finished_at: datetime | None


class PromptWriterState(BaseModel):
    ready: bool = Field(description="Whether Refine can be pressed (the writer is switched on).")


def refinement_out(row: PromptRefinement) -> PromptRefinementOut:
    return PromptRefinementOut(
        id=row.id,
        purpose=row.purpose,
        status=row.status,
        prompt=row.prompt,
        said=row.said,
        reason=row.reason,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


@router.get("/prompt-writer", response_model=PromptWriterState)
async def prompt_writer_state(s: Read) -> PromptWriterState:
    del s
    return PromptWriterState(ready=prompt_refinements.writer_active())


@router.post("/prompt-refinements", response_model=PromptRefinementOut, status_code=202)
async def ask_prompt_refinement(
    body: PromptRefinementIn, s: Write, maker: Maker
) -> PromptRefinementOut:
    """Asks the prompt writer to rewrite the words (202): follow it with GET until it is
    ``done`` (the instruction is in ``prompt``) or ``failed``. 409 ``writer_not_ready`` while
    the writer is being tested; 422 ``words_required`` for only spaces."""
    async with tenant_session(s.ctx, maker) as session:
        org = await session.get(Organization, s.ctx.org_id)
        if org is None or await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        row = await prompt_refinements.request(
            session,
            s.ctx,
            s.brand_id,
            purpose=body.purpose,
            words=body.text,
            links=body.links,
            pictures=body.pictures,
            videos=body.videos,
            max_length=body.max_length,
            realm=org.data_realm,
        )
        return refinement_out(row)


@router.get("/prompt-refinements/{refinement_id}", response_model=PromptRefinementOut)
async def get_prompt_refinement(refinement_id: UUID, s: Read, maker: Maker) -> PromptRefinementOut:
    async with tenant_session(s.ctx, maker) as session:
        return refinement_out(await prompt_refinements.get(session, s.brand_id, refinement_id))
