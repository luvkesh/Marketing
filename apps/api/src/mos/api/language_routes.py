"""Brand languages and language versions of approved content (backlog H.6.1, H.6.2,
``mos.languages``). Languages and the glossary need ``guidelines.write``; writing a version
``creative.write``; deciding one ``content.approve`` and not being its writer; reading
``brand.read``."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.languages import service
from mos.languages.models import LANGUAGES, BrandLanguage, ContentTranslation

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
    author_user_id: UUID
    decided_by: UUID | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime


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
