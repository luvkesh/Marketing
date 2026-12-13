"""Reading what model calls sent and received (backlog 2.3.6): the ledger rows of a set of
generations with their redacted transcripts (``model_transcript``), for an agent execution's
page. Transcripts are stored redacted (``redaction.py``); nothing here un-redacts."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.model_gateway.models import ModelTranscript, ModelUsage


async def calls(
    session: AsyncSession, generation_ids: Sequence[UUID], *, with_transcripts: bool
) -> list[tuple[ModelUsage, ModelTranscript | None]]:
    """Every attempt of the generations, in the order they were made, each with its
    transcript when asked for and stored (storage can be turned off)."""
    if not generation_ids:
        return []
    usage = list(
        await session.scalars(
            select(ModelUsage)
            .where(ModelUsage.generation_id.in_(list(generation_ids)))
            .order_by(ModelUsage.created_at, ModelUsage.attempt, ModelUsage.id)
        )
    )
    found: dict[UUID, ModelTranscript] = {}
    if with_transcripts and usage:
        rows = await session.scalars(
            select(ModelTranscript).where(ModelTranscript.usage_id.in_([u.id for u in usage]))
        )
        found = {t.usage_id: t for t in rows}
    return [(u, found.get(u.id)) for u in usage]
