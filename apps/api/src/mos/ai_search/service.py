"""AI search visibility: do AI assistants name the business when customers ask?

A person keeps a short list of questions customers ask in the brand's category. A check asks
every active question to every assistant that can be reached (``mos.connectors.ai_search``:
twins for demo, answered at once; a live assistant needs the platform's key for it and is
asked by the connector worker, one answer at a time, ``AiSearchCheck``) and reads each
answer in code (``mos.ai_search.detect``): was the business named, was its site cited, which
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
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.ai_search import advice as advising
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
from mos.core.config import Settings
from mos.core.countries import is_country
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.timezones import known_zone
from mos.outbox import service as outbox
from mos.research.models import ResearchSource
from mos.tenancy.models import Brand
from mos.website.models import Site, SiteAuditIssue

DEFAULT_COUNTRY = "IN"
CHECK_REQUESTED = "ai_search.check_requested"
NO_KEYS = assistants.Keys()


def keys_from(settings: Settings) -> assistants.Keys:
    return assistants.Keys(
        openai=settings.openai_api_key,
        gemini=settings.gemini_api_key,
        perplexity=settings.perplexity_api_key,
        claude=settings.anthropic_api_key,
        deepseek=settings.deepseek_api_key,
        claude_model=settings.ai_search_claude_model,
        deepseek_model=settings.ai_search_deepseek_model,
        openai_model=settings.ai_search_openai_model,
        gemini_model=settings.ai_search_gemini_model,
        perplexity_effort=settings.ai_search_perplexity_effort,
    )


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
    if not is_country(country):
        raise ProblemError(
            422, "validation_failed", "that is not a country: choose one from the list"
        )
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
    # An answer repeats the question, so one with the business's name in it would tell
    # nothing about whether the assistant brings the business up (bug t2-1).
    mine = await own(session, brand_id)
    if named := detect.first_name(text, [*mine.names, *mine.domains]):
        raise ProblemError(
            422,
            "names_business",
            f"leave your business name ({named}) out: ask as a customer who does not know you",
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


def providers(realm: str, keys: assistants.Keys = NO_KEYS) -> list[Provider]:
    """Which assistants a check in this realm can ask, and what a missing one needs."""
    out = []
    for key in assistants.PROVIDERS:
        simulated = realm == "demo"
        available = simulated or (realm == "live" and keys.has(key))
        out.append(
            Provider(
                key=key,
                name=assistants.NAMES[key],
                available=available,
                simulated=simulated,
                needs=None if available else assistants.NEEDS[key],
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
        question=row.question,
    )
    row.status = "answered"
    row.asked_at = datetime.now(UTC)
    row.model = reading.model[:100]
    row.answer = reading.text[:MAX_ANSWER]
    row.named, row.named_as, row.cited = facts.named, facts.named_as, facts.cited
    row.sources, row.competitors = facts.sources, facts.competitors
    row.suggestions_html = reading.suggestions_html


async def brand_today(session: AsyncSession, brand_id: UUID, now: datetime | None = None) -> date:
    """Today in the brand's time zone."""
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return (now or datetime.now(UTC)).astimezone(known_zone(brand.timezone)).date()


async def start_check(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    realm: str,
    keys: assistants.Keys = NO_KEYS,
) -> AiSearchCheck:
    """Asks every active question to every assistant this realm can reach. Demo twins
    answer at once; live answers wait for the connector worker (``CHECK_REQUESTED``). One
    check a day per brand and realm."""
    user = _person(ctx)
    asked = await questions(session, brand_id, "active")
    if not asked:
        raise ProblemError(409, "no_questions", "add a question customers ask first")
    reach = providers(realm, keys)
    if not any(p.available for p in reach):
        raise ProblemError(
            409,
            "no_assistant_reachable",
            f"no {realm} assistant can be asked yet",
            {p.key: p.needs for p in reach},
        )
    mine = await own(session, brand_id)
    rivals = await _rivals(session, brand_id)
    check = AiSearchCheck(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        # The business's own day: a check at 00:30 IST is the new day's (bug t2-9).
        checked_on=await brand_today(session, brand_id),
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
            twin = assistants.reader(p.key, realm, world, before or 0)
            if not p.available:
                row.status = "unavailable"
                row.reason = f"needs_key: {p.needs}"[:300]
            elif twin is not None:
                try:
                    _answered(row, await twin.ask(q.text, mine.country), check, rivals)
                except assistants.ReadFailedError as err:
                    row.status, row.reason = "failed", f"{err.code}: {err.detail}"[:300]
            else:
                waiting += 1
            session.add(row)
    if waiting == 0:
        check.status, check.finished_at = "done", datetime.now(UTC)
    await session.flush()
    if waiting:
        await outbox.emit(
            session,
            ctx,
            CHECK_REQUESTED,
            "ai_search_check",
            check.id,
            {"realm": realm, "waiting": waiting},
            brand_id=brand_id,
        )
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


# --- the connector worker's part (live answers) ------------------------------------------


async def waiting_ids(
    maker: async_sessionmaker[AsyncSession], org_id: UUID, check_id: UUID
) -> list[UUID]:
    ctx = OrgContext(org_id, "system", None)
    async with tenant_session(ctx, maker) as session:
        return list(
            await session.scalars(
                select(AiSearchAnswer.id)
                .where(AiSearchAnswer.check_id == check_id, AiSearchAnswer.status == "waiting")
                .order_by(AiSearchAnswer.provider, AiSearchAnswer.id)
            )
        )


async def ask(
    maker: async_sessionmaker[AsyncSession],
    org_id: UUID,
    answer_id: UUID,
    reader_for: Callable[[str], assistants.Reader | None],
    *,
    last_try: bool = True,
) -> str:
    """Asks one waiting answer's assistant and stores what it said. No transaction is open
    while the assistant is asked. Returns the answer's status; ``waiting`` when the
    assistant was busy and this was not the last try (the caller asks again)."""
    ctx = OrgContext(org_id, "system", None)
    async with tenant_session(ctx, maker) as session:
        row = await session.get(AiSearchAnswer, answer_id)
        if row is None or row.status != "waiting":
            return row.status if row else "gone"
        check = await session.get(AiSearchCheck, row.check_id)
        if check is None:
            return "gone"
        question, provider, country = row.question, row.provider, check.country
    reader = reader_for(provider)
    reading: assistants.Reading | None = None
    reason: str | None = None
    status = "failed"
    if reader is None:
        status, reason = "unavailable", f"needs_key: {assistants.NEEDS[provider]}"
    else:
        try:
            reading = await reader.ask(question, country)
        except assistants.ReadFailedError as err:
            if err.retry and not last_try:
                return "waiting"
            reason = f"{err.code}: {err.detail}"
    async with tenant_session(ctx, maker) as session:
        row = await session.get(AiSearchAnswer, answer_id, with_for_update=True)
        if row is None or row.status != "waiting":
            return row.status if row else "gone"
        check = await session.get(AiSearchCheck, row.check_id)
        if reading is not None and check is not None:
            _answered(row, reading, check, await _rivals(session, row.brand_id))
        else:
            row.status, row.reason = status, (reason or "not_asked")[:300]
        await session.flush()
        return row.status


async def finish(maker: async_sessionmaker[AsyncSession], org_id: UUID, check_id: UUID) -> None:
    """Closes a check: an answer still waiting was not asked (never "not named")."""
    ctx = OrgContext(org_id, "system", None)
    async with tenant_session(ctx, maker) as session:
        check = await session.get(AiSearchCheck, check_id, with_for_update=True)
        if check is None or check.status == "done":
            return
        rows = await answers(session, [check_id])
        for row in rows:
            if row.status == "waiting":
                row.status, row.reason = "failed", "not_asked: the check ended before it was asked"
        check.status, check.finished_at = "done", datetime.now(UTC)
        await session.flush()
        count = {s: sum(1 for r in rows if r.status == s) for s in ("answered", "failed")}
        await audit.record(
            session,
            ctx,
            "ai_search.check.finished",
            "ai_search_check",
            check.id,
            {"realm": check.data_realm, **count},
        )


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


# --- what to fix -------------------------------------------------------------------------

MAX_PAGES = 500


@dataclass(frozen=True)
class Advice:
    check: AiSearchCheck | None
    suggestions: list[advising.Suggestion]
    # How many pages of the brand's own site were looked at for a match.
    pages_known: int


async def advice(session: AsyncSession, brand_id: UUID, realm: str) -> Advice:
    """Suggestions from the newest finished check of this realm (``mos.ai_search.advice``)."""
    check = await session.scalar(
        select(AiSearchCheck)
        .where(
            AiSearchCheck.brand_id == brand_id,
            AiSearchCheck.data_realm == realm,
            AiSearchCheck.status == "done",
        )
        .order_by(AiSearchCheck.checked_on.desc(), AiSearchCheck.id.desc())
        .limit(1)
    )
    if check is None:
        return Advice(None, [], 0)
    rows = [r for r in await answers(session, [check.id]) if r.status == "answered"]
    domains = list(check.domains)
    pages: dict[str, advising.Page] = {}
    if domains:
        found = await session.execute(
            select(ResearchSource.url, ResearchSource.title)
            .where(ResearchSource.brand_id == brand_id, ResearchSource.kind == "web_page")
            .order_by(ResearchSource.retrieved_at.desc(), ResearchSource.id.desc())
            .limit(MAX_PAGES * 4)
        )
        for url, title in found:
            if url and detect.on_domain(url, domains) and len(pages) < MAX_PAGES:
                pages.setdefault(advising.page_key(url), advising.Page(url, title))
    issues: dict[str, list[str]] = {}
    open_issues = await session.execute(
        select(SiteAuditIssue.url, SiteAuditIssue.detail)
        .where(SiteAuditIssue.brand_id == brand_id, SiteAuditIssue.status == "open")
        .order_by(SiteAuditIssue.severity, SiteAuditIssue.kind, SiteAuditIssue.id)
        .limit(2000)
    )
    for url, detail in open_issues:
        issues.setdefault(advising.page_key(url), []).append(detail)
    suggestions = advising.advise(
        [
            advising.Answer(
                id=str(r.id),
                question_id=str(r.question_id),
                question=r.question,
                provider=r.provider,
                named=bool(r.named),
                cited=bool(r.cited),
                sources=list(r.sources),
                competitors=list(r.competitors),
            )
            for r in rows
        ],
        list(pages.values()),
        issues,
        dict(assistants.NAMES),
        has_site=bool(domains),
    )
    return Advice(check, suggestions, len(pages))
