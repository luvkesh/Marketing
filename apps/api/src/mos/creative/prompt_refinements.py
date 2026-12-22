"""Refine my prompt (owner, 2026-12-22: "Every text area within the application should have a
refine my prompt ... to convert the prompt to a proper instruction that AI can use to
generate images / videos").

A person who writes presses Refine on a text box whose words go to the AI. ``request``
records their words, what the box is for (a picture, a video, a post, or anything else), the
links and how many pictures and videos they added, and the box's limit; its outbox event
starts the ``PromptRefinement`` workflow (``mos.orchestration.prompt_refinement``), which has
the prompt writer (``d4.prompt_writer``) rewrite the words as a clear instruction. ``record``
keeps it. The person's words never change here: the text box offers the instruction, and the
person keeps it, changes it or goes back to their own words. Nothing is made, sent or
changed outside the app, so this is not an Action Gateway action. The writer is free (no
credits): what it helps make is paid for when it is made. Every write is audited.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import PromptRequest, PromptRewrite
from mos.agents.registry import registry
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative.models import OPEN_PROMPT_REFINEMENT, PromptRefinement
from mos.outbox import service as outbox
from mos.tenancy.models import Brand

WRITER: Final = "d4.prompt_writer"
REQUESTED: Final = "creative.prompt_refinement_requested"
MAX_TEXT: Final = 4_000
MAX_LINKS: Final = 10
MAX_FILES: Final = 20


def writer_active() -> bool:
    """Whether the prompt writer has an active version (it needs a passing evaluation)."""
    return registry().get(WRITER) is not None


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks for a refined prompt")
    return ctx.actor_id


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    purpose: str,
    words: str,
    links: list[str],
    pictures: int,
    videos: int,
    max_length: int,
    realm: str,
) -> PromptRefinement:
    """Asks the prompt writer to rewrite ``words``. Refused while the writer has no active
    version (it is being tested) or the words are only spaces."""
    who = _person(ctx)
    if "creative.write" not in ctx.permissions:
        raise ProblemError(403, "forbidden", "refining a prompt needs 'creative.write'")
    if not writer_active():
        raise ProblemError(
            409, "writer_not_ready", "the prompt writer is not switched on yet: it is being tested"
        )
    if not words.strip():
        raise ProblemError(422, "words_required", "write a few words first")
    row = PromptRefinement(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        purpose=purpose,
        words=words,
        links=list(dict.fromkeys(link.strip() for link in links if link.strip()))[:MAX_LINKS],
        pictures=pictures,
        videos=videos,
        max_length=max_length,
        status="requested",
        requested_by=who,
        data_realm=realm,
    )
    session.add(row)
    await session.flush()
    data = {
        "brand_id": str(brand_id),
        "purpose": purpose,
        "characters": len(words),
        "links": len(row.links),
        "pictures": pictures,
        "videos": videos,
    }
    await audit.record(
        session, ctx, "creative.prompt_refinement_requested", "prompt_refinement", row.id, data
    )
    await outbox.emit(session, ctx, REQUESTED, "prompt_refinement", row.id, data, brand_id=brand_id)
    return row


async def get(session: AsyncSession, brand_id: UUID, refinement_id: UUID) -> PromptRefinement:
    row = await session.get(PromptRefinement, refinement_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("prompt refinement")
    return row


async def _locked(session: AsyncSession, refinement_id: UUID) -> PromptRefinement:
    row = await session.get(PromptRefinement, refinement_id, with_for_update=True)
    if row is None:
        raise not_found("prompt refinement")
    return row


async def writer_input(session: AsyncSession, row: PromptRefinement) -> PromptRequest:
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    return PromptRequest(
        brand_name=brand.name[:200],
        language=brand.default_language[:50],
        purpose=row.purpose,
        text=row.words,
        links=row.links,
        pictures=row.pictures,
        videos=row.videos,
        max_length=row.max_length,
    )


async def start(
    session: AsyncSession, ctx: OrgContext, refinement_id: UUID, instance_id: UUID
) -> PromptRefinement:
    row = await _locked(session, refinement_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the prompt writer is already at work")
    row.status = "working"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "creative.prompt_refinement_started",
        "prompt_refinement",
        row.id,
        {"brand_id": str(row.brand_id), "workflow_instance_id": str(instance_id)},
    )
    return row


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    refinement_id: UUID,
    execution_id: UUID,
    output: PromptRewrite,
    now: datetime,
) -> PromptRefinement:
    """Keeps the writer's instruction for the text box to offer."""
    row = await _locked(session, refinement_id)
    if row.status not in OPEN_PROMPT_REFINEMENT:
        raise ProblemError(409, "prompt_refinement_closed", "the prompt writer already answered")
    row.status = "done"
    row.agent_execution_id = execution_id
    row.prompt = output.prompt[: row.max_length]
    row.said = output.said[:500]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "creative.prompt_refinement_done",
        "prompt_refinement",
        row.id,
        {
            "brand_id": str(row.brand_id),
            "agent_execution_id": str(execution_id),
            "characters": len(row.prompt),
            "confidence": output.confidence,
        },
    )
    return row


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, refinement_id: UUID, reason: str, now: datetime
) -> PromptRefinement:
    """The writer could not run or gave no usable answer: the person's words stay as they
    were and they can press Refine again."""
    row = await _locked(session, refinement_id)
    if row.status not in OPEN_PROMPT_REFINEMENT:
        return row
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "creative.prompt_refinement_failed",
        "prompt_refinement",
        row.id,
        {"brand_id": str(row.brand_id), "reason": row.reason},
    )
    return row
