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
  the version as the same number (in any script's digits, grouped the Western or Indian
  way: ``२``, ``1,50,000``), so a claim's figures cannot change in translation;
- ``prices_set@1`` (a version for a market, backlog L.3): each price in the original
  (``mos.core.prices``) has one in the version, every one in the market's currency (a rupee
  word such as "Rs" is the market's rupee, INR in the original);
  when that currency is not the original's, the prices are left out of ``figures_kept``
  (their amounts are the person's to write) and every other figure is still kept.

A version that fails a check cannot be approved. Approving needs ``content.approve`` and a
person who did not write it (creator is never the final reviewer); approving a new version
supersedes the language's approved one.
"""

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.catalog.models import Market
from mos.core import prices
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import formats
from mos.creative.models import ChannelAdaptation
from mos.languages.models import LANGUAGES, MAX_TERMS, BrandLanguage, ContentTranslation

CHECKS_VERSION: Final = 2
Language = Literal[
    "en-IN",
    "hi-IN",
    "ta-IN",
    "te-IN",
    "bn-IN",
    "mr-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "pa-IN",
    "or-IN",
    "as-IN",
    "ur-IN",
]
_NUMBER: Final = re.compile(r"\d+(?:[.,\u066b\u066c]\d+)*")
# Digit grouping, Western (150,000) or Indian (1,50,000): the same number either way.
_GROUPED: Final = re.compile(r"^\d{1,3}(?:,\d{2})*,\d{3}(?:\.\d+)?$|^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
# The most fields a version has, items in a list field and characters in one text: as the
# translator's draft (``mos.agents.contracts.TranslatedField``) and a master's body allow.
MAX_FIELDS: Final = 60
MAX_TEXT: Final = 20_000


_FieldName = Annotated[str, Field(min_length=1, max_length=60)]
_Text = Annotated[str, Field(max_length=MAX_TEXT)]
_Texts = Annotated[list[_Text], Field(max_length=MAX_FIELDS)]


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
    market_id: UUID | None = None
    copy_: dict[_FieldName, _Text | _Texts] = Field(alias="copy", max_length=MAX_FIELDS)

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


def _figure(text: str) -> str:
    """A figure as a number, however it is written: native digits as ASCII (``२`` is ``2``,
    ``٢`` is ``2``) and digit grouping dropped (``1,299`` is ``1299``, ``1,50,000`` is
    ``150,000``)."""
    plain = prices.ascii_digits(text)
    return plain.replace(",", "") if _GROUPED.match(plain) else plain


def _flat(value: Any) -> str:
    return value if isinstance(value, str) else " ".join(str(v) for v in value)


def check(
    original: dict[str, Any],
    version: dict[str, Any],
    limits: Any,
    glossary: list[str],
    currency: str | None = None,
) -> dict[str, Any]:
    """Each check's findings: ``{"passed", "version", "checks": {name: [finding]}}``.
    ``currency``: the market's, for a version for a market (adds ``prices_set@1``)."""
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
    found: dict[str, list[str]] = {
        "fields_match@1": fields,
        "format_limits@1": limit_findings,
        "glossary_kept@1": terms,
    }
    kept_source, kept_target = source, target
    if currency is not None:
        asked, written = prices.find(source), prices.find(target, currency)
        price_findings = [
            f"{p.text}: not in {currency}" for p in written if currency not in p.currencies
        ]
        if len(written) != len(asked):
            price_findings.append(
                f"the original has {len(asked)} prices, the version {len(written)}"
            )
        found["prices_set@1"] = price_findings
        if any(currency not in p.currencies for p in asked):
            kept_source = prices.without_prices(source)
            kept_target = prices.without_prices(target, currency)
    have = {_figure(n) for n in _NUMBER.findall(kept_target)}
    found["figures_kept@1"] = [
        f"{n}: missing"
        for n in dict.fromkeys(_NUMBER.findall(kept_source))
        if _figure(n) not in have
    ]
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


async def target_of(
    session: AsyncSession,
    brand_id: UUID,
    adaptation_id: UUID,
    language: str,
    market_id: UUID | None,
) -> tuple[ChannelAdaptation, BrandLanguage, Market | None]:
    """What a version would be written for: an approved adaptation, in one of the brand's
    languages (not its main one, unless for a market), for one of its markets in one of the
    market's languages."""
    adaptation = await _adaptation(session, brand_id, adaptation_id)
    if adaptation.status != "approved":
        raise ProblemError(
            409, "adaptation_not_approved", "only approved content gets language versions"
        )
    settings = await languages_of(session, brand_id)
    if settings is None or language not in settings.languages:
        raise ProblemError(
            422, "language_not_used", f"{language} is not one of the brand's languages"
        )
    target = None
    if market_id is not None:
        target = await session.get(Market, market_id)
        if target is None or target.brand_id != brand_id:
            raise not_found("market")
        if target.status == "exited":
            raise ProblemError(409, "market_exited", "the business no longer sells there")
        if language not in target.languages:
            raise ProblemError(
                422,
                "market_language",
                f"{language} is not one of the market's languages: add it to the market",
            )
    elif language == settings.main_language:
        raise ProblemError(
            422, "main_language", "the original is already in the brand's main language"
        )
    return adaptation, settings, target


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    adaptation_id: UUID,
    body: TranslationIn,
    *,
    drafted_by: UUID | None = None,
) -> ContentTranslation:
    """A new version, written by the person in ``ctx`` or, with ``drafted_by``, drafted by
    that translator run (backlog L.4): any person who may approve then decides it."""
    if drafted_by is None and ctx.user_id is None:
        raise ProblemError(403, "forbidden", "a person writes a language version")
    adaptation, settings, target = await target_of(
        session, brand_id, adaptation_id, body.language, body.market_id
    )
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"tr:{adaptation.id}", 0)))
    )
    same = (
        ContentTranslation.adaptation_id == adaptation.id,
        ContentTranslation.language == body.language,
        ContentTranslation.market_id.is_(None)
        if body.market_id is None
        else ContentTranslation.market_id == body.market_id,
    )
    latest = await session.scalar(select(func.max(ContentTranslation.version)).where(*same))
    await session.execute(
        update(ContentTranslation)
        .where(*same, ContentTranslation.status == "draft")
        .values(status="superseded")
    )
    glossary = [str(t["term"]) for t in settings.glossary]
    copy = {k: v if isinstance(v, str) else list(v) for k, v in body.copy_.items()}
    row = ContentTranslation(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        adaptation_id=adaptation.id,
        language=body.language,
        market_id=body.market_id,
        version=(latest or 0) + 1,
        status="draft",
        copy=copy,
        checks=check(
            adaptation.copy,
            copy,
            formats.limits(adaptation.channel, adaptation.format),
            glossary,
            target.currency if target else None,
        ),
        data_realm=adaptation.data_realm,
        author_user_id=None if drafted_by else ctx.user_id,
        author_execution_id=drafted_by,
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
            "market_id": str(row.market_id) if row.market_id else None,
            "version": row.version,
            "passed": row.checks["passed"],
            "drafted_by": str(drafted_by) if drafted_by else None,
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
        .order_by(
            ContentTranslation.language,
            ContentTranslation.market_id.nulls_first(),
            ContentTranslation.version.desc(),
        )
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
                ContentTranslation.market_id.is_(None)
                if row.market_id is None
                else ContentTranslation.market_id == row.market_id,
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
        {
            "adaptation_id": str(row.adaptation_id),
            "language": row.language,
            "market_id": str(row.market_id) if row.market_id else None,
        },
    )
    await session.refresh(row)
    return row


async def market_in_use(
    session: AsyncSession, brand_id: UUID, market_id: UUID
) -> set[tuple[str, str]]:
    """The (language, currency) pairs versions were written for in the market: its currency
    and those languages stay while they are there (the market's own currency is the one)."""
    rows = await session.execute(
        select(ContentTranslation.language, Market.currency)
        .join(Market, Market.id == ContentTranslation.market_id)
        .where(ContentTranslation.market_id == market_id, Market.brand_id == brand_id)
        .distinct()
    )
    return {(str(language), str(currency)) for language, currency in rows}
