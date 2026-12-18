"""Brand languages and language versions (backlog H.6.1, H.6.2).

A language version is the copy of an approved channel adaptation in another of the brand's
languages, written by a person for now (the translator agent comes later, as a draft until
evaluated). Every version is checked in code when written (``CHECKS_VERSION``):

- ``fields_match@1``: the same fields as the original, and as many items in each list field;
- ``format_limits@1``: within the format's limits (``mos.creative.formats``), counted in
  the translated script;
- ``glossary_kept@1``: every glossary term found in the original appears in the version
  exactly as written;
- ``figures_kept@1``: every number in the original (prices, percentages, dates) appears in
  the version in the same digits, so a claim's figures cannot change in translation.

A version that fails a check cannot be approved. Approving needs ``content.approve`` and a
person who did not write it (creator is never the final reviewer); approving a new version
supersedes the language's approved one.
"""

import re
from datetime import UTC, datetime
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import formats
from mos.creative.models import ChannelAdaptation
from mos.languages.models import LANGUAGES, MAX_TERMS, BrandLanguage, ContentTranslation

CHECKS_VERSION: Final = 1
Language = Literal[
    "en-IN", "hi-IN", "ta-IN", "te-IN", "bn-IN", "mr-IN", "gu-IN", "kn-IN", "ml-IN", "pa-IN"
]
_NUMBER: Final = re.compile(r"\d+(?:[.,]\d+)*")


class TermIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    term: str = Field(min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=200)


class LanguagesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    languages: list[Language] = Field(min_length=1, max_length=len(LANGUAGES))
    main_language: Language
    glossary: list[TermIn] = Field(default_factory=list, max_length=MAX_TERMS)

    @model_validator(mode="after")
    def _main(self) -> "LanguagesIn":
        if len(set(self.languages)) != len(self.languages):
            raise ValueError("each language once")
        if self.main_language not in self.languages:
            raise ValueError("the main language is one of the languages")
        terms = [t.term.strip() for t in self.glossary]
        if len(set(terms)) != len(terms):
            raise ValueError("each glossary term once")
        return self


class TranslationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Language
    copy_: dict[str, str | list[str]] = Field(alias="copy")

    @field_validator("copy_")
    @classmethod
    def _texts(cls, copy: dict[str, str | list[str]]) -> dict[str, str | list[str]]:
        if not copy:
            raise ValueError("a version has copy")
        return copy


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _why(self) -> "DecisionIn":
        if self.decision == "reject" and not self.note:
            raise ValueError("a rejection says why")
        return self


# --- brand languages ----------------------------------------------------------------------------


async def languages_of(session: AsyncSession, brand_id: UUID) -> BrandLanguage | None:
    found: BrandLanguage | None = await session.scalar(
        select(BrandLanguage).where(BrandLanguage.brand_id == brand_id)
    )
    return found


async def save_languages(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: LanguagesIn
) -> tuple[BrandLanguage, bool]:
    row = await languages_of(session, brand_id)
    created = row is None
    if row is None:
        row = BrandLanguage(organization_id=ctx.org_id, brand_id=brand_id)
        session.add(row)
    row.languages = list(body.languages)
    row.main_language = body.main_language
    row.glossary = [
        {"term": t.term.strip(), "note": t.note.strip() if t.note else None} for t in body.glossary
    ]
    row.updated_by = ctx.user_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "brand_language.saved",
        "brand_language",
        row.id,
        {"languages": row.languages, "main": row.main_language, "terms": len(row.glossary)},
    )
    await session.refresh(row)
    return row, created


# --- checks (pure) ------------------------------------------------------------------------------


def _flat(value: Any) -> str:
    return value if isinstance(value, str) else " ".join(str(v) for v in value)


def check(
    original: dict[str, Any], version: dict[str, Any], limits: Any, glossary: list[str]
) -> dict[str, Any]:
    """Each check's findings: ``{"passed", "version", "checks": {name: [finding]}}``."""
    fields: list[str] = []
    for key in sorted(set(original) | set(version)):
        if key not in version:
            fields.append(f"{key}: missing")
        elif key not in original:
            fields.append(f"{key}: not in the original")
        elif isinstance(original[key], list) != isinstance(version[key], list):
            fields.append(f"{key}: a list in one and text in the other")
        elif isinstance(original[key], list) and len(original[key]) != len(version[key]):
            fields.append(
                f"{key}: {len(version[key])} items, the original has {len(original[key])}"
            )
    limit_findings = (
        []
        if limits is None
        else [f"{b.field}: {b.rule}" for b in formats.text_breaches(limits, version)]
    )
    source = " ".join(_flat(v) for v in original.values())
    target = " ".join(_flat(v) for v in version.values())
    terms = [f"{t}: not kept as written" for t in glossary if t in source and t not in target]
    have = _NUMBER.findall(target)
    figures = [f"{n}: missing" for n in dict.fromkeys(_NUMBER.findall(source)) if n not in have]
    found = {
        "fields_match@1": fields,
        "format_limits@1": limit_findings,
        "glossary_kept@1": terms,
        "figures_kept@1": figures,
    }
    return {
        "passed": not any(found.values()),
        "version": CHECKS_VERSION,
        "checks": found,
    }


# --- language versions --------------------------------------------------------------------------


async def _adaptation(
    session: AsyncSession, brand_id: UUID, adaptation_id: UUID
) -> ChannelAdaptation:
    row = await session.get(ChannelAdaptation, adaptation_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("adaptation")
    return row


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    adaptation_id: UUID,
    body: TranslationIn,
) -> ContentTranslation:
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "a person writes a language version")
    adaptation = await _adaptation(session, brand_id, adaptation_id)
    if adaptation.status != "approved":
        raise ProblemError(
            409, "adaptation_not_approved", "only approved content gets language versions"
        )
    settings = await languages_of(session, brand_id)
    if settings is None or body.language not in settings.languages:
        raise ProblemError(
            422, "language_not_used", f"{body.language} is not one of the brand's languages"
        )
    if body.language == settings.main_language:
        raise ProblemError(
            422, "main_language", "the original is already in the brand's main language"
        )
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"tr:{adaptation.id}", 0)))
    )
    latest = await session.scalar(
        select(func.max(ContentTranslation.version)).where(
            ContentTranslation.adaptation_id == adaptation.id,
            ContentTranslation.language == body.language,
        )
    )
    await session.execute(
        update(ContentTranslation)
        .where(
            ContentTranslation.adaptation_id == adaptation.id,
            ContentTranslation.language == body.language,
            ContentTranslation.status == "draft",
        )
        .values(status="superseded")
    )
    glossary = [str(t["term"]) for t in settings.glossary]
    copy = {k: v if isinstance(v, str) else list(v) for k, v in body.copy_.items()}
    row = ContentTranslation(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        adaptation_id=adaptation.id,
        language=body.language,
        version=(latest or 0) + 1,
        status="draft",
        copy=copy,
        checks=check(
            adaptation.copy, copy, formats.limits(adaptation.channel, adaptation.format), glossary
        ),
        data_realm=adaptation.data_realm,
        author_user_id=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "content_translation.written",
        "content_translation",
        row.id,
        {
            "adaptation_id": str(adaptation.id),
            "language": row.language,
            "version": row.version,
            "passed": row.checks["passed"],
        },
    )
    await session.refresh(row)
    return row


async def get(session: AsyncSession, brand_id: UUID, translation_id: UUID) -> ContentTranslation:
    row = await session.get(ContentTranslation, translation_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("language version")
    return row


async def of_adaptation(
    session: AsyncSession, brand_id: UUID, adaptation_id: UUID
) -> list[ContentTranslation]:
    await _adaptation(session, brand_id, adaptation_id)
    rows = await session.scalars(
        select(ContentTranslation)
        .where(ContentTranslation.adaptation_id == adaptation_id)
        .order_by(ContentTranslation.language, ContentTranslation.version.desc())
    )
    return list(rows)


async def decide(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, translation_id: UUID, body: DecisionIn
) -> ContentTranslation:
    row = await session.get(ContentTranslation, translation_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("language version")
    if row.status != "draft":
        raise ProblemError(409, "already_decided", f"the version is {row.status}")
    if ctx.user_id == row.author_user_id:
        raise ProblemError(
            403, "creator_cannot_review", "another person reviews the version you wrote"
        )
    if body.decision == "approve" and not row.checks.get("passed"):
        raise ProblemError(409, "checks_failed", "fix what the checks found in a new version")
    now = datetime.now(UTC)
    if body.decision == "approve":
        await session.execute(
            update(ContentTranslation)
            .where(
                ContentTranslation.adaptation_id == row.adaptation_id,
                ContentTranslation.language == row.language,
                ContentTranslation.status == "approved",
            )
            .values(status="superseded")
        )
    row.status = "approved" if body.decision == "approve" else "rejected"
    row.decided_by, row.decided_at, row.decision_note = ctx.user_id, now, body.note
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"content_translation.{row.status}",
        "content_translation",
        row.id,
        {"adaptation_id": str(row.adaptation_id), "language": row.language},
    )
    await session.refresh(row)
    return row
