"""The AI drafts a language version (backlog L.4).

A person who writes asks (``ask``) for a draft of an approved adaptation in one of the
brand's languages, or for one of its markets. The ``TranslationDraft`` workflow starts from
the outbox event and gives the translator the original's texts with their limits, the
brand's glossary, the claims the content may use and, for a market, its name, country,
currency and places.

The agent writes text, nothing else. Code turns it into a version in the run's name
(``mos.languages.service.create`` with ``drafted_by``), with the same checks a person's
version gets: a price left in another currency, a figure lost or a name changed fails them,
and nobody can approve it until a person writes a version that passes. The agent never
approves anything; any person who may approve decides its version.
"""

from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import (
    CopyClaim,
    GlossaryTerm,
    NoteField,
    TranslationDraft,
    TranslationMarket,
    TranslationRequest,
)
from mos.agents.models import AgentExecution
from mos.agents.registry import registry
from mos.audit import service as audit
from mos.core import places
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import claims, formats, media
from mos.creative.models import ChannelAdaptation, MasterContent
from mos.languages import service
from mos.languages.models import OPEN_TRANSLATION_RUN, TranslationRun
from mos.outbox import service as outbox
from mos.tenancy.models import Brand

TRANSLATOR: Final = "d4.translator"
DRAFT_CONTRACT: Final = "creative.translation_draft@1"
REQUESTED: Final = "languages.translation_run_requested"
WRITE: Final = "creative.write"


def translator_active() -> bool:
    """Whether the translator has an active version (it needs a passing evaluation)."""
    return registry().get(TRANSLATOR) is not None


async def listed(
    session: AsyncSession, brand_id: UUID, adaptation_id: UUID, limit: int = 10
) -> list[TranslationRun]:
    """The asks on an adaptation, newest first."""
    rows = await session.scalars(
        select(TranslationRun)
        .where(TranslationRun.brand_id == brand_id, TranslationRun.adaptation_id == adaptation_id)
        .order_by(TranslationRun.created_at.desc(), TranslationRun.id.desc())
        .limit(limit)
    )
    return list(rows)


async def ask(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    adaptation_id: UUID,
    language: str,
    market_id: UUID | None,
) -> TranslationRun:
    """A person who writes asks the AI to draft a version."""
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks the AI for a draft")
    if WRITE not in ctx.permissions:
        raise ProblemError(403, "forbidden", f"needs {WRITE}")
    adaptation, _, _ = await service.target_of(
        session, brand_id, adaptation_id, language, market_id
    )
    if not translator_active():
        raise ProblemError(
            409, "translator_unavailable", "the AI translator is not switched on yet"
        )
    busy = next(
        (
            r
            for r in await listed(session, brand_id, adaptation.id)
            if r.status in OPEN_TRANSLATION_RUN
            and r.language == language
            and r.market_id == market_id
        ),
        None,
    )
    if busy is not None:
        raise ProblemError(
            409,
            "draft_in_progress",
            "the AI is already drafting this version",
            {"run_id": str(busy.id)},
        )
    row = TranslationRun(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        adaptation_id=adaptation.id,
        language=language,
        market_id=market_id,
        status="requested",
        requested_by=ctx.actor_id,
    )
    session.add(row)
    await session.flush()
    data = {
        "brand_id": str(brand_id),
        "adaptation_id": str(adaptation.id),
        "language": language,
        "market_id": str(market_id) if market_id else None,
    }
    await audit.record(session, ctx, "translation_run.requested", "translation_run", row.id, data)
    await outbox.emit(session, ctx, REQUESTED, "translation_run", row.id, data, brand_id=brand_id)
    return row


async def _locked(session: AsyncSession, run_id: UUID) -> TranslationRun:
    row = await session.get(TranslationRun, run_id, with_for_update=True)
    if row is None:
        raise not_found("translation run")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, run_id: UUID, instance_id: UUID
) -> TranslationRun:
    row = await _locked(session, run_id)
    if row.status != "requested":
        return row
    row.status, row.workflow_instance_id = "working", instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "translation_run.started",
        "translation_run",
        row.id,
        {"workflow_instance_id": str(instance_id)},
    )
    return row


async def translator_input(session: AsyncSession, row: TranslationRun) -> TranslationRequest:
    """What the translator reads: the original's texts with their limits, the glossary, the
    claims the content may use and the market, if any."""
    adaptation, settings, market = await service.target_of(
        session, row.brand_id, row.adaptation_id, row.language, row.market_id
    )
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    parent = await session.get(MasterContent, adaptation.master_content_id)
    known = await claims.by_id(session, set(parent.claim_ids) if parent else set())
    found = formats.limits(adaptation.channel, adaptation.format)
    limits = {} if found is None else {t.field: t for t in found.texts}
    fields = []
    for name, text in media.copy_texts(adaptation.copy):
        limit = limits.get(name.partition("[")[0])
        fields.append(
            NoteField(
                name=name,
                text=text,
                max_length=limit.max_length if limit else None,
                counting=limit.counting if limit else "characters",
            )
        )
    return TranslationRequest(
        brand_name=brand.name[:200],
        source_language=settings.main_language,
        language=row.language,
        market=None
        if market is None
        else TranslationMarket(
            name=(market.region or market.country)[:200],
            country=market.country,
            currency=market.currency,
            places=[places.name(places.parse(p))[:120] for p in market.places],
        ),
        content=f"{adaptation.channel} {adaptation.format}",
        fields=fields,
        glossary=[
            GlossaryTerm(term=str(t["term"])[:100], note=(t.get("note") or None))
            for t in settings.glossary
        ],
        claims=[
            CopyClaim(claim_id=c.id, text=c.claim_text[:2_000])
            for c in known.values()
            if c.brand_id == row.brand_id
        ][:20],
    )


def copy_of(original: dict[str, Any], texts: dict[str, str]) -> dict[str, str | list[str]]:
    """The draft's texts in the original's shape (list items from ``field[i]``). A field the
    draft left out stays out, so the version's checks name it."""
    copy: dict[str, str | list[str]] = {}
    for key, value in original.items():
        if isinstance(value, list):
            items = [texts.get(f"{key}[{i}]") for i in range(len(value))]
            if all(i is not None for i in items):
                copy[key] = [i for i in items if i is not None]
        elif isinstance(value, str) and key in texts:
            copy[key] = texts[key]
    return copy


async def _close(
    session: AsyncSession, ctx: OrgContext, row: TranslationRun, status: str, reason: str | None
) -> TranslationRun:
    row.status, row.reason, row.finished_at = status, reason, datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"translation_run.{status}",
        "translation_run",
        row.id,
        {
            "reason": reason,
            "result_translation_id": str(row.result_translation_id)
            if row.result_translation_id
            else None,
        },
    )
    return row


async def record_draft(
    session: AsyncSession, ctx: OrgContext, run_id: UUID, execution_id: UUID
) -> TranslationRun:
    """Keeps the translator's text from its stored run as a version in the run's name,
    checked like any other."""
    row = await _locked(session, run_id)
    if row.status != "working":
        return row
    run = await session.get(AgentExecution, execution_id)
    if run is None or run.brand_id != row.brand_id:
        raise not_found("agent execution")
    if run.status != "succeeded" or run.output_contract != DRAFT_CONTRACT or run.output is None:
        raise ProblemError(422, "no_output", "the run gave no usable draft")
    row.agent_execution_id = run.id
    draft = TranslationDraft.model_validate(run.output)
    adaptation = await session.get(ChannelAdaptation, row.adaptation_id)
    if adaptation is None:
        raise not_found("adaptation")
    row.notes = (draft.notes or "").strip()[:2_000] or None
    copy = copy_of(adaptation.copy, {f.name: f.text for f in draft.fields})
    if not copy:
        return await _close(session, ctx, row, "failed", "The draft had no text for the post.")
    body = service.TranslationIn.model_validate(
        {"language": row.language, "market_id": row.market_id, "copy": copy}
    )
    try:
        async with session.begin_nested():
            version = await service.create(
                session, ctx, row.brand_id, row.adaptation_id, body, drafted_by=run.id
            )
    except ProblemError as problem:
        return await _close(session, ctx, row, "failed", f"The draft was refused: {problem.title}")
    row.result_translation_id = version.id
    return await _close(session, ctx, row, "done", None)


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, run_id: UUID, reason: str
) -> TranslationRun:
    row = await _locked(session, run_id)
    if row.status not in OPEN_TRANSLATION_RUN:
        return row
    return await _close(session, ctx, row, "failed", reason[:1000])
