"""Brand languages and language versions of approved content (backlog H.6.1, H.6.2,
``mos.languages``). Languages and the glossary need ``guidelines.write``; writing a version
``creative.write``, as does asking the AI to draft one (backlog L.4); deciding one
``content.approve`` and not being its writer; reading ``brand.read``."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.languages import drafts, service
from mos.languages.models import LANGUAGES, BrandLanguage, ContentTranslation, TranslationRun

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["languages"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Settings = Annotated[BrandScope, Depends(brand_scope("guidelines.write"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Approve = Annotated[BrandScope, Depends(brand_scope("content.approve"))]


class TermOut(BaseModel):
    term: str
    note: str | None


class BrandLanguagesOut(BaseModel):
    languages: list[str]
    main_language: str
    glossary: list[TermOut]
    supported: list[str]
    updated_at: datetime


class TranslationOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: UUID
    adaptation_id: UUID
    language: str
    market_id: UUID | None
    version: int
    status: str
    copy_: dict[str, Any] = Field(alias="copy")
    checks: dict[str, Any]
    data_realm: str
    # A person wrote it, or the translator's run drafted it.
    author_user_id: UUID | None
    author_execution_id: UUID | None
    decided_by: UUID | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime


class DraftAskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: service.Language
    market_id: UUID | None = None


class TranslationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    adaptation_id: UUID
    language: str
    market_id: UUID | None
    status: str
    requested_by: UUID
    result_translation_id: UUID | None
    notes: str | None
    reason: str | None
    created_at: datetime
    finished_at: datetime | None


class TranslationRunsOut(BaseModel):
    # Whether the AI translator is switched on (it needs a passing evaluation).
    ai_can_draft: bool
    runs: list[TranslationRunOut]


def languages_out(row: BrandLanguage) -> BrandLanguagesOut:
    return BrandLanguagesOut(
        languages=row.languages,
        main_language=row.main_language,
        glossary=[TermOut.model_validate(t) for t in row.glossary],
        supported=list(LANGUAGES),
        updated_at=row.updated_at,
    )


def translation_out(row: ContentTranslation) -> TranslationOut:
    return TranslationOut(
        id=row.id,
        adaptation_id=row.adaptation_id,
        language=row.language,
        market_id=row.market_id,
        version=row.version,
        status=row.status,
        copy_=row.copy,
        checks=row.checks,
        data_realm=row.data_realm,
        author_user_id=row.author_user_id,
        author_execution_id=row.author_execution_id,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        decision_note=row.decision_note,
        created_at=row.created_at,
    )


@router.put("/languages", response_model=BrandLanguagesOut)
async def save_languages(
    body: service.LanguagesIn, s: Settings, maker: Maker, response: Response
) -> Any:
    """The languages the brand publishes in, its main one and the glossary (201 the first
    time)."""
    async with tenant_session(s.ctx, maker) as session:
        row, created = await service.save_languages(session, s.ctx, s.brand_id, body)
        out = languages_out(row)
    response.status_code = 201 if created else 200
    return out


@router.get("/languages", response_model=BrandLanguagesOut | None)
async def get_languages(s: Read, maker: Maker) -> Any:
    """``null`` until the brand sets its languages."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.languages_of(session, s.brand_id)
        return None if row is None else languages_out(row)


@router.post(
    "/adaptations/{adaptation_id}/translations", response_model=TranslationOut, status_code=201
)
async def write_translation(
    adaptation_id: UUID, body: service.TranslationIn, s: Write, maker: Maker
) -> Any:
    """A new version in one language, or for a market (``market_id``: in its language, its
    prices in its currency), checked as written. 409 ``adaptation_not_approved``,
    ``market_exited``; 422 ``language_not_used``, ``main_language``, ``market_language``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.create(session, s.ctx, s.brand_id, adaptation_id, body)
        return translation_out(row)


@router.get("/adaptations/{adaptation_id}/translations", response_model=list[TranslationOut])
async def list_translations(adaptation_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.of_adaptation(session, s.brand_id, adaptation_id)
        return [translation_out(r) for r in rows]


@router.get("/translations/{translation_id}", response_model=TranslationOut)
async def get_translation(translation_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return translation_out(await service.get(session, s.brand_id, translation_id))


@router.post("/translations/{translation_id}/decision", response_model=TranslationOut)
async def decide_translation(
    translation_id: UUID, body: service.DecisionIn, s: Approve, maker: Maker
) -> Any:
    """Approve (needs every check passed) or reject (with why). 403
    ``creator_cannot_review``; 409 ``already_decided``, ``checks_failed``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.decide(session, s.ctx, s.brand_id, translation_id, body)
        return translation_out(row)


@router.post(
    "/adaptations/{adaptation_id}/translation-drafts",
    response_model=TranslationRunOut,
    status_code=202,
)
async def ask_translation_draft(
    adaptation_id: UUID, body: DraftAskIn, s: Write, maker: Maker
) -> Any:
    """Asks the AI to draft a version in one language, or for a market. Its text becomes a
    version checked like any other, and a person approves it. 409 ``translator_unavailable``,
    ``draft_in_progress`` and the errors of writing a version."""
    async with tenant_session(s.ctx, maker) as session:
        row: TranslationRun = await drafts.ask(
            session, s.ctx, s.brand_id, adaptation_id, body.language, body.market_id
        )
        return TranslationRunOut.model_validate(row)


@router.get("/adaptations/{adaptation_id}/translation-drafts", response_model=TranslationRunsOut)
async def list_translation_drafts(adaptation_id: UUID, s: Read, maker: Maker) -> Any:
    """The asks on an adaptation, newest first."""
    async with tenant_session(s.ctx, maker) as session:
        await service.of_adaptation(session, s.brand_id, adaptation_id)
        rows = await drafts.listed(session, s.brand_id, adaptation_id)
        return TranslationRunsOut(
            ai_can_draft=drafts.translator_active(),
            runs=[TranslationRunOut.model_validate(r) for r in rows],
        )
