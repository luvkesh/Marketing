"""AI search visibility: do AI assistants name the business when customers ask?

A person keeps a short list of questions customers ask in the brand's category. A check asks
every active question to every assistant that can be reached (``mos.connectors.ai_search``:
twins for demo; a live assistant needs the platform's key for it) and reads each answer in
code (``mos.ai_search.detect``): was the business named, was its site cited, which
competitors were. The assistants are sent the question and a country only, never the
brand's name.

Answers are samples. An assistant gives different answers to the same question, and the
apps people use add memory and location, so every number here says how many sampled answers
it counts and is never an exact share of what customers see. An assistant that could not be
asked is unavailable, not "not named" (missing is not zero).

Asking changes nothing outside, so it is not an Action Gateway action. Every write is
audited.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ai_search import detect
from mos.ai_search.models import (
    MAX_ACTIVE_QUESTIONS,
    MAX_ANSWER,
    MAX_DOMAINS,
    MAX_NAMES,
    QUESTION_STATUSES,
    AiSearchAnswer,
    AiSearchCheck,
    AiSearchProfile,
    AiSearchQuestion,
)
from mos.audit import service as audit
from mos.catalog.models import Competitor
from mos.connectors import ai_search as assistants
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.tenancy.models import Brand
from mos.website.models import Site

DEFAULT_COUNTRY = "IN"
DOMAIN = r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person chooses what is asked")
    return ctx.user_id


@dataclass(frozen=True)
class Own:
    """What counts as the business in an answer."""

    names: list[str]
    domains: list[str]
    country: str
    # The part a person typed (the rest comes from the brand and its sites).
    extra_names: list[str]
    extra_domains: list[str]


def _unique(values: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for v in values:
        seen.setdefault(detect.fold(v), v)
    return list(seen.values())


async def own(session: AsyncSession, brand_id: UUID) -> Own:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    row = await session.scalar(select(AiSearchProfile).where(AiSearchProfile.brand_id == brand_id))
    sites = list(
        await session.scalars(
            select(Site.domain)
            .where(Site.brand_id == brand_id, Site.status == "active")
            .order_by(Site.domain)
        )
    )
    extra_names = list(row.names) if row else []
    extra_domains = list(row.domains) if row else []
    return Own(
        names=_unique([brand.name, *extra_names]),
        domains=_unique([detect.domain_of(d) for d in [*extra_domains, *sites]]),
        country=row.country if row else DEFAULT_COUNTRY,
        extra_names=extra_names,
        extra_domains=extra_domains,
    )


async def set_profile(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    names: list[str],
    domains: list[str],
    country: str,
) -> Own:
    user = _person(ctx)
    names = _unique([" ".join(n.split()) for n in names if n.strip()])
    if len(names) > MAX_NAMES or any(len(detect.fold(n)) < detect.MIN_NAME for n in names):
        raise ProblemError(
            422,
            "validation_failed",
            f"at most {MAX_NAMES} names, each of {detect.MIN_NAME} characters or more",
        )
    cleaned = _unique([detect.domain_of(d) for d in domains if d.strip()])
    if len(cleaned) > MAX_DOMAINS or any(not re.fullmatch(DOMAIN, d) for d in cleaned):
        raise ProblemError(
            422, "validation_failed", f"at most {MAX_DOMAINS} domains like example.com"
        )
    country = country.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", country):
        raise ProblemError(422, "validation_failed", "a two-letter country code like IN")
    row = await session.scalar(
        select(AiSearchProfile).where(AiSearchProfile.brand_id == brand_id).with_for_update()
    )
    before = (
        {"names": list(row.names), "domains": list(row.domains), "country": row.country}
        if row
        else None
    )
    if row is None:
        row = AiSearchProfile(id=uuid7(), organization_id=ctx.org_id, brand_id=brand_id)
        session.add(row)
    row.names, row.domains, row.country, row.updated_by = names, cleaned, country, user
    await session.flush()
    after = {"names": names, "domains": cleaned, "country": country}
    if before != after:
        await audit.record(
            session,
            ctx,
            "ai_search.profile.changed",
            "ai_search_profile",
            row.id,
            {"before": before, "after": after},
        )
    return await own(session, brand_id)


# --- questions -------------------------------------------------------------------------


async def add_question(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, text: str
) -> AiSearchQuestion:
    user = _person(ctx)
    text = " ".join(text.split())
    if not 5 <= len(text) <= 300:
        raise ProblemError(422, "validation_failed", "a question has 5 to 300 characters")
    active = await session.scalar(
        select(func.count()).where(
            AiSearchQuestion.brand_id == brand_id, AiSearchQuestion.status == "active"
        )
    )
    if (active or 0) >= MAX_ACTIVE_QUESTIONS:
        raise ProblemError(
            422, "too_many_questions", f"at most {MAX_ACTIVE_QUESTIONS} active questions"
        )
    row = AiSearchQuestion(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        text=text,
        text_key=detect.fold(text),
        status="active",
        created_by=user,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "already_asked", "this question is on the list already") from None
    await audit.record(
        session, ctx, "ai_search.question.added", "ai_search_question", row.id, {"text": text}
    )
    return row


async def get_question(
    session: AsyncSession, brand_id: UUID, question_id: UUID
) -> AiSearchQuestion:
    row = await session.get(AiSearchQuestion, question_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("question")
    return row


async def questions(
    session: AsyncSession, brand_id: UUID, status: str | None = None
) -> list[AiSearchQuestion]:
    q = select(AiSearchQuestion).where(AiSearchQuestion.brand_id == brand_id)
    if status is not None:
        q = q.where(AiSearchQuestion.status == status)
    return list(await session.scalars(q.order_by(AiSearchQuestion.created_at, AiSearchQuestion.id)))


async def change_question(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, question_id: UUID, status: str
) -> AiSearchQuestion:
    _person(ctx)
    if status not in QUESTION_STATUSES:
        raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
    row = await session.get(AiSearchQuestion, question_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("question")
    if row.status == status:
        return row
    if status == "active":
        active = await session.scalar(
            select(func.count()).where(
                AiSearchQuestion.brand_id == brand_id, AiSearchQuestion.status == "active"
            )
        )
        if (active or 0) >= MAX_ACTIVE_QUESTIONS:
            raise ProblemError(
                422, "too_many_questions", f"at most {MAX_ACTIVE_QUESTIONS} active questions"
            )
    before, row.status = row.status, status
    await session.flush()
    await audit.record(
        session,
        ctx,
        "ai_search.question.changed",
        "ai_search_question",
        row.id,
        {"before": {"status": before}, "after": {"status": status}},
    )
    return row


# --- checks ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Provider:
    key: str
    name: str
    available: bool
    simulated: bool
    needs: str | None


def providers(realm: str) -> list[Provider]:
    """Which assistants a check in this realm can ask, and what a missing one needs."""
    out = []
    for key in assistants.PROVIDERS:
        r = assistants.reader(key, realm, assistants.World("probe"))
        out.append(
            Provider(
                key=key,
                name=assistants.NAMES[key],
                available=r is not None,
                simulated=bool(r and r.simulated),
                needs=None if r is not None else assistants.NEEDS[key],
            )
        )
    return out


async def _rivals(session: AsyncSession, brand_id: UUID) -> list[detect.Rival]:
    rows = await session.scalars(
        select(Competitor).where(Competitor.brand_id == brand_id).order_by(Competitor.name)
    )
    return [detect.Rival(str(r.id), r.name, list(r.domains or [])) for r in rows]


def _answered(
    row: AiSearchAnswer,
    reading: assistants.Reading,
    check: AiSearchCheck,
    rivals: list[detect.Rival],
) -> None:
    facts = detect.read(
        reading.text,
        [(s.url, s.title, s.domain) for s in reading.sources],
        names=list(check.names),
        domains=list(check.domains),
        rivals=rivals,
    )
    row.status = "answered"
    row.asked_at = datetime.now(UTC)
    row.model = reading.model[:100]
    row.answer = reading.text[:MAX_ANSWER]
    row.named, row.named_as, row.cited = facts.named, facts.named_as, facts.cited
    row.sources, row.competitors = facts.sources, facts.competitors
    row.suggestions_html = reading.suggestions_html


async def start_check(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, realm: str
) -> AiSearchCheck:
    """Asks every active question to every assistant this realm can reach. Demo twins
    answer at once. One check a day per brand and realm."""
    user = _person(ctx)
    asked = await questions(session, brand_id, "active")
    if not asked:
        raise ProblemError(409, "no_questions", "add a question customers ask first")
    reach = providers(realm)
    if not any(p.available for p in reach):
        raise ProblemError(
            409,
            "no_assistant_reachable",
            f"no {realm} assistant can be asked yet",
            {p.key: p.needs for p in reach},
        )
    mine = await own(session, brand_id)
    rivals = await _rivals(session, brand_id)
    now = datetime.now(UTC)
    check = AiSearchCheck(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        checked_on=now.date(),
        status="running",
        names=mine.names,
        domains=mine.domains,
        country=mine.country,
        requested_by=user,
        data_realm=realm,
    )
    try:
        async with session.begin_nested():
            session.add(check)
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "checked_today", "today's check was made already; the next one is tomorrow"
        ) from None
    before = await session.scalar(
        select(func.count()).where(
            AiSearchCheck.brand_id == brand_id,
            AiSearchCheck.data_realm == realm,
            AiSearchCheck.id != check.id,
        )
    )
    world = assistants.World(
        brand=mine.names[0],
        domain=mine.domains[0] if mine.domains else None,
        rivals=[(r.name, r.domains[0] if r.domains else None) for r in rivals],
    )
    waiting = 0
    for q in asked:
        for p in reach:
            row = AiSearchAnswer(
                id=uuid7(),
                organization_id=ctx.org_id,
                brand_id=brand_id,
                check_id=check.id,
                question_id=q.id,
                question=q.text,
                provider=p.key,
                status="waiting",
                data_realm=realm,
            )
            reader = assistants.reader(p.key, realm, world, before or 0)
            if reader is None:
                row.status = "unavailable"
                row.reason = f"needs_key: {p.needs}"[:300]
            elif reader.simulated:
                try:
                    _answered(row, await reader.ask(q.text, mine.country), check, rivals)
                except assistants.ReadFailedError as err:
                    row.status, row.reason = "failed", f"{err.code}: {err.detail}"[:300]
            else:
                waiting += 1
            session.add(row)
    if waiting == 0:
        check.status, check.finished_at = "done", datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "ai_search.check.started",
        "ai_search_check",
        check.id,
        {
            "realm": realm,
            "questions": len(asked),
            "assistants": [p.key for p in reach if p.available],
            "unavailable": [p.key for p in reach if not p.available],
            "status": check.status,
        },
    )
    return check


async def get_check(session: AsyncSession, brand_id: UUID, check_id: UUID) -> AiSearchCheck:
    row = await session.get(AiSearchCheck, check_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("check")
    return row


async def checks(
    session: AsyncSession, brand_id: UUID, realm: str | None = None, limit: int = 30
) -> list[AiSearchCheck]:
    q = select(AiSearchCheck).where(AiSearchCheck.brand_id == brand_id)
    if realm is not None:
        q = q.where(AiSearchCheck.data_realm == realm)
    return list(
        await session.scalars(
            q.order_by(AiSearchCheck.checked_on.desc(), AiSearchCheck.id.desc()).limit(limit)
        )
    )


async def answers(session: AsyncSession, check_ids: list[UUID]) -> list[AiSearchAnswer]:
    if not check_ids:
        return []
    return list(
        await session.scalars(
            select(AiSearchAnswer)
            .where(AiSearchAnswer.check_id.in_(check_ids))
            .order_by(AiSearchAnswer.question, AiSearchAnswer.provider, AiSearchAnswer.id)
        )
    )


@dataclass(frozen=True)
class Tally:
    """Sampled answers of one assistant (or all of them) in one check."""

    provider: str | None
    asked: int
    answered: int
    named: int
    cited: int


def tallies(rows: list[AiSearchAnswer]) -> list[Tally]:
    """One tally for all assistants (``provider`` None), then one per assistant asked."""

    def one(key: str | None, part: list[AiSearchAnswer]) -> Tally:
        got = [r for r in part if r.status == "answered"]
        return Tally(
            provider=key,
            asked=len(part),
            answered=len(got),
            named=sum(1 for r in got if r.named),
            cited=sum(1 for r in got if r.cited),
        )

    out = [one(None, rows)]
    for key in assistants.PROVIDERS:
        part = [r for r in rows if r.provider == key]
        if part:
            out.append(one(key, part))
    return out


def rivals_named(rows: list[AiSearchAnswer]) -> list[dict[str, Any]]:
    """Competitors by how many answered samples named them, most first."""
    count: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r.status != "answered":
            continue
        for c in r.competitors:
            if not c.get("named"):
                continue
            entry = count.setdefault(
                c["competitor_id"],
                {"competitor_id": c["competitor_id"], "name": c["name"], "answers": 0},
            )
            entry["answers"] += 1
    return sorted(count.values(), key=lambda e: (-e["answers"], e["name"]))
