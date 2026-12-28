"""Quiz Hook: make a quiz, put it live, take answers, work out the result, keep details.

The result is worked out here, in code, never by a model: each answer gives points to one or
more results, the result with the most points wins, and a tie goes to the result listed
first. The same answers always give the same result.

Details are asked for after the result is shown, never before: the result is not held back
for an address. The page says what the details are kept for (to send the result and answer
about it) and offers marketing in a box per channel, left unticked. An opt-in from a quiz is
recorded as a consent event (method ``form``) naming the quiz's notice and version; an
address on the do-not-contact list stays on it (a typed address is not proof it is theirs).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import Integer, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.contacts import addresses
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.paylinks import links
from mos.quizzes.models import MAX_INTRO, MAX_KEY, MAX_TITLE, Quiz, QuizResponse
from mos.tenancy.models import Brand, Organization

MAX_QUESTIONS: Final = 10
MAX_ANSWERS: Final = 6
MAX_OUTCOMES: Final = 6
MAX_TEXT: Final = 200
MAX_RESULT_TEXT: Final = 600
MAX_POINTS: Final = 5
# How long after the result a person may still leave their details.
DETAILS_WINDOW: Final = timedelta(hours=24)
NOTICE: Final = "quiz-notice-1"
KEY = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def notice_words(brand: str) -> str:
    """What the page says beside the details form. Its wording is ``NOTICE``: change the
    words and the version together, so every consent names the words the person saw."""
    return (
        f"{brand} keeps the details you give here to send you your result and to answer you "
        "about it. Tick a box only if you also want offers. You can stop them at any time: "
        "reply STOP on WhatsApp, or use the unsubscribe link in any email."
    )


def notice_version(quiz: Quiz) -> str:
    return f"{NOTICE}:{quiz.id}:v{quiz.version}"


def _key(value: str) -> str:
    text = value.strip()
    if not (1 <= len(text) <= MAX_KEY) or not KEY.match(text):
        raise ValueError("a key is lower-case letters, digits, - or _ (at most 40)")
    return text


def _words(value: str, limit: int) -> str:
    text = " ".join(value.split())
    if not text:
        raise ValueError("write something here")
    if len(text) > limit:
        raise ValueError(f"at most {limit} characters")
    return text


class QuizAnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    text: str
    points: dict[str, int] = Field(
        description="Points this answer gives each result it leans towards (1 to 5)."
    )

    _k = field_validator("key")(_key)

    @field_validator("text")
    @classmethod
    def _t(cls, v: str) -> str:
        return _words(v, MAX_TEXT)

    @field_validator("points")
    @classmethod
    def _p(cls, v: dict[str, int]) -> dict[str, int]:
        if not v:
            raise ValueError("an answer leans towards at least one result")
        if any(not (1 <= n <= MAX_POINTS) for n in v.values()):
            raise ValueError(f"points are 1 to {MAX_POINTS}")
        return v


class QuizQuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    text: str
    answers: list[QuizAnswerIn] = Field(min_length=2, max_length=MAX_ANSWERS)

    _k = field_validator("key")(_key)

    @field_validator("text")
    @classmethod
    def _t(cls, v: str) -> str:
        return _words(v, MAX_TEXT)


class QuizOutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    title: str
    text: str
    link_url: str | None = Field(
        default=None, description="A page of the business's own to send them to (HTTPS)."
    )

    _k = field_validator("key")(_key)

    @field_validator("title")
    @classmethod
    def _ti(cls, v: str) -> str:
        return _words(v, MAX_TEXT)

    @field_validator("text")
    @classmethod
    def _te(cls, v: str) -> str:
        return _words(v, MAX_RESULT_TEXT)


class QuizIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    intro: str | None = None
    questions: list[QuizQuestionIn] = Field(min_length=1, max_length=MAX_QUESTIONS)
    outcomes: list[QuizOutcomeIn] = Field(min_length=2, max_length=MAX_OUTCOMES)
    asks_email: bool = True
    asks_phone: bool = True

    @field_validator("title")
    @classmethod
    def _ti(cls, v: str) -> str:
        return _words(v, MAX_TITLE)

    @field_validator("intro")
    @classmethod
    def _in(cls, v: str | None) -> str | None:
        return None if v is None or not v.strip() else _words(v, MAX_INTRO)

    @model_validator(mode="after")
    def _whole(self) -> "QuizIn":
        results = [o.key for o in self.outcomes]
        if len(set(results)) != len(results):
            raise ValueError("each result needs its own key")
        if len({q.key for q in self.questions}) != len(self.questions):
            raise ValueError("each question needs its own key")
        reached: set[str] = set()
        for q in self.questions:
            if len({a.key for a in q.answers}) != len(q.answers):
                raise ValueError(f"each answer of “{q.text}” needs its own key")
            for a in q.answers:
                unknown = set(a.points) - set(results)
                if unknown:
                    raise ValueError(f"“{a.text}” gives points to a result that is not listed")
                reached |= set(a.points)
        missing = [o.title for o in self.outcomes if o.key not in reached]
        if missing:
            raise ValueError(f"no answer leads to “{missing[0]}”")
        if not (self.asks_email or self.asks_phone):
            raise ValueError("ask for an email address, a phone number or both")
        return self


def _checked(body: QuizIn) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    outcomes = []
    for o in body.outcomes:
        try:
            url = links.destination(o.link_url) if o.link_url else None
        except ProblemError as exc:
            raise ProblemError(422, "invalid_url", f"“{o.title}”: {exc.title}") from None
        outcomes.append({"key": o.key, "title": o.title, "text": o.text, "link_url": url})
    return [q.model_dump() for q in body.questions], outcomes


def result_of(
    quiz_questions: Sequence[dict[str, Any]],
    outcomes: Sequence[dict[str, Any]],
    picked: Sequence[str],
) -> str:
    """The result's key for one answer per question (``picked``, in question order). Raises
    ``ProblemError`` 422 ``invalid_answers`` when the answers do not fit the questions."""
    if len(picked) != len(quiz_questions):
        raise ProblemError(422, "invalid_answers", "answer every question once")
    totals = {o["key"]: 0 for o in outcomes}
    for question, key in zip(quiz_questions, picked, strict=True):
        answer = next((a for a in question["answers"] if a["key"] == key), None)
        if answer is None:
            raise ProblemError(422, "invalid_answers", "that answer is not one of the choices")
        for outcome, points in answer["points"].items():
            if outcome in totals:
                totals[outcome] += int(points)
    best = max(totals.values())
    # The first listed of the results with the most points.
    return str(next(o["key"] for o in outcomes if totals[o["key"]] == best))


async def get(session: AsyncSession, brand_id: UUID, quiz_id: UUID) -> Quiz:
    row = await session.scalar(select(Quiz).where(Quiz.brand_id == brand_id, Quiz.id == quiz_id))
    if row is None:
        raise not_found("quiz")
    return row


async def listed(session: AsyncSession, brand_id: UUID) -> list[Quiz]:
    return list(
        await session.scalars(
            select(Quiz)
            .where(Quiz.brand_id == brand_id)
            .order_by(Quiz.created_at.desc(), Quiz.id.desc())
            .limit(200)
        )
    )


@dataclass(frozen=True)
class Counts:
    finished: int
    left_details: int
    email_ok: int
    whatsapp_ok: int


async def counts(
    session: AsyncSession, brand_id: UUID, quiz_ids: Sequence[UUID]
) -> dict[UUID, Counts]:
    if not quiz_ids:
        return {}
    rows = await session.execute(
        select(
            QuizResponse.quiz_id,
            func.count(),
            func.count(QuizResponse.details_at),
            func.sum(QuizResponse.email_ok.cast(Integer)),
            func.sum(QuizResponse.whatsapp_ok.cast(Integer)),
        )
        .where(QuizResponse.brand_id == brand_id, QuizResponse.quiz_id.in_(quiz_ids))
        .group_by(QuizResponse.quiz_id)
    )
    return {qid: Counts(int(n), int(d), int(e or 0), int(w or 0)) for qid, n, d, e, w in rows}


async def outcome_counts(session: AsyncSession, quiz: Quiz) -> dict[str, int]:
    rows = await session.execute(
        select(QuizResponse.outcome_key, func.count())
        .where(QuizResponse.brand_id == quiz.brand_id, QuizResponse.quiz_id == quiz.id)
        .group_by(QuizResponse.outcome_key)
    )
    return {key: int(n) for key, n in rows}


@dataclass(frozen=True)
class Answered:
    response: QuizResponse
    contact: Contact | None


async def responses(session: AsyncSession, quiz: Quiz, limit: int = 50) -> list[Answered]:
    rows = await session.execute(
        select(QuizResponse, Contact)
        .outerjoin(Contact, Contact.id == QuizResponse.contact_id)
        .where(QuizResponse.brand_id == quiz.brand_id, QuizResponse.quiz_id == quiz.id)
        .order_by(QuizResponse.created_at.desc(), QuizResponse.id.desc())
        .limit(limit)
    )
    return [Answered(r, c) for r, c in rows]


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: QuizIn, *, realm: str
) -> Quiz:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person makes the brand's quizzes")
    questions, outcomes = _checked(body)
    row = Quiz(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        title=body.title,
        intro=body.intro,
        questions=questions,
        outcomes=outcomes,
        asks_email=body.asks_email,
        asks_phone=body.asks_phone,
        status="draft",
        version=1,
        data_realm=realm,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "quizzes.created",
        "quiz",
        row.id,
        {"questions": len(questions), "outcomes": len(outcomes)},
    )
    return row


async def update(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, quiz_id: UUID, body: QuizIn
) -> Quiz:
    """Changes the quiz. Once it has been live, each change is a new version, so earlier
    answers keep the version (and notice) they were given under."""
    row = await get(session, brand_id, quiz_id)
    questions, outcomes = _checked(body)
    row.title, row.intro = body.title, body.intro
    row.questions, row.outcomes = questions, outcomes
    row.asks_email, row.asks_phone = body.asks_email, body.asks_phone
    if row.published_at is not None:
        row.version += 1
    await session.flush()
    await audit.record(session, ctx, "quizzes.updated", "quiz", row.id, {"version": row.version})
    return row


async def set_status(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, quiz_id: UUID, status: str
) -> Quiz:
    """``live`` puts a draft or closed quiz on its page; ``closed`` takes it off (the page
    then says it has ended, and earlier answers stay)."""
    row = await get(session, brand_id, quiz_id)
    if status not in ("live", "closed"):
        raise ProblemError(422, "validation_failed", "live or closed")
    if row.status == status:
        return row
    now = datetime.now(UTC)
    if status == "live":
        row.published_at = row.published_at or now
        row.closed_at = None
    else:
        if row.status == "draft":
            raise ProblemError(409, "quiz_not_live", "the quiz has not been put live yet")
        row.closed_at = now
    row.status = status
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"quizzes.{'published' if status == 'live' else 'closed'}",
        "quiz",
        row.id,
        {"version": row.version},
    )
    return row


# --- the public page ------------------------------------------------------------------------


async def brand_name(session: AsyncSession, brand_id: UUID) -> str:
    return await session.scalar(select(Brand.name).where(Brand.id == brand_id)) or ""


async def answer(
    session: AsyncSession, ctx: OrgContext, quiz: Quiz, picked: Sequence[str]
) -> QuizResponse:
    """Keeps one finished quiz and its result. ``ctx`` is the system's."""
    if quiz.status != "live":
        raise ProblemError(409, "quiz_closed", "this quiz has ended")
    outcome = result_of(quiz.questions, quiz.outcomes, picked)
    row = QuizResponse(
        organization_id=quiz.organization_id,
        brand_id=quiz.brand_id,
        quiz_id=quiz.id,
        quiz_version=quiz.version,
        answers=list(picked),
        outcome_key=outcome,
        email_ok=False,
        whatsapp_ok=False,
        data_realm=quiz.data_realm,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row, ["created_at"])
    await audit.record(
        session,
        ctx,
        "quizzes.answered",
        "quiz_response",
        row.id,
        {"quiz_id": str(quiz.id), "outcome": outcome},
    )
    return row


async def response_of(session: AsyncSession, quiz: Quiz, response_id: UUID) -> QuizResponse:
    row = await session.scalar(
        select(QuizResponse).where(
            QuizResponse.brand_id == quiz.brand_id,
            QuizResponse.quiz_id == quiz.id,
            QuizResponse.id == response_id,
        )
    )
    if row is None:
        raise not_found("answer")
    return row


def details_open(quiz: Quiz, row: QuizResponse, now: datetime | None = None) -> bool:
    """Whether details can still be left for this answer."""
    at = now or datetime.now(UTC)
    return (
        quiz.status == "live" and row.details_at is None and at - row.created_at <= DETAILS_WINDOW
    )


@dataclass(frozen=True)
class DetailsIn:
    name: str | None
    email: str | None
    phone: str | None
    email_ok: bool
    whatsapp_ok: bool


async def leave_details(
    session: AsyncSession, ctx: OrgContext, quiz: Quiz, response_id: UUID, body: DetailsIn
) -> QuizResponse:
    """The person's details for one finished quiz, once, within a day of the result. Finds
    or makes the brand's contact; each ticked box records an opt-in for its channel."""
    row = await session.scalar(
        select(QuizResponse)
        .where(
            QuizResponse.brand_id == quiz.brand_id,
            QuizResponse.quiz_id == quiz.id,
            QuizResponse.id == response_id,
        )
        .with_for_update()
    )
    if row is None:
        raise not_found("answer")
    now = datetime.now(UTC)
    if row.details_at is not None:
        raise ProblemError(409, "details_given", "your details are already with us")
    if now - row.created_at > DETAILS_WINDOW:
        raise ProblemError(409, "details_too_late", "please take the quiz again")
    if quiz.status != "live":
        raise ProblemError(409, "quiz_closed", "this quiz has ended")
    email = body.email.strip() if body.email and body.email.strip() else None
    phone = body.phone.strip() if body.phone and body.phone.strip() else None
    if (email and not quiz.asks_email) or (phone and not quiz.asks_phone):
        raise ProblemError(422, "validation_failed", "this quiz does not ask for that")
    country = await session.scalar(
        select(Organization.country).where(Organization.id == quiz.organization_id)
    )
    email = addresses.parse("email", email) if email else None
    phone = addresses.parse("phone", phone, addresses.calling_code(country)) if phone else None
    if email is None and phone is None:
        raise ProblemError(422, "address_required", "give an email address or a phone number")
    if body.email_ok and email is None:
        raise ProblemError(422, "validation_failed", "give an email address for offers by email")
    if body.whatsapp_ok and phone is None:
        raise ProblemError(422, "validation_failed", "give a phone number for WhatsApp offers")
    contact = await contacts.of_form(
        session,
        ctx,
        quiz.brand_id,
        email=email,
        phone=phone,
        name=body.name,
        realm=quiz.data_realm,
        tag="quiz",
    )
    version = f"{NOTICE}:{quiz.id}:v{row.quiz_version}"
    for channel, ok in (("email", body.email_ok), ("whatsapp", body.whatsapp_ok)):
        if not ok:
            continue
        await contacts.record_consent(
            session,
            ctx,
            contact,
            contacts.ConsentIn(
                channel=channel,
                status="opted_in",
                method="form",
                evidence=f"Ticked the {channel} offers box after the quiz “{quiz.title}” "
                f"(answer {row.id}).",
                occurred_at=now,
                notice_version=version,
            ),
            methods=("form",),
            source_ref=f"quiz_response:{row.id}",
        )
    row.contact_id = contact.id
    row.details_at = now
    row.email_ok, row.whatsapp_ok = body.email_ok, body.whatsapp_ok
    await session.flush()
    await audit.record(
        session,
        ctx,
        "quizzes.details_left",
        "quiz_response",
        row.id,
        {"contact_id": str(contact.id), "email_ok": body.email_ok, "whatsapp_ok": body.whatsapp_ok},
    )
    return row
