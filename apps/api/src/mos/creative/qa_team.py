"""The QA team (backlog Q.1): every draft is read by several reviewers before a person is
asked to approve it.

1. The deterministic checks (``mos.creative.qa``) run first; a version that fails them goes
   no further.
2. The Brand Guardian (``d5.brand_guardian``) checks the brand's rules and claims.
3. The content critic (``d5.content_critic``) judges the craft as a demanding editor:
   clarity, spelling and grammar, the hook, the call to action, fit for the channel and the
   audience, the brand's voice, and, for text that will be spoken, words a voice can read
   two ways (``read_aloud``). Each shortcoming comes with an exact fix or advice.

How strict the critic is depends on who wrote the version, decided here in code: the AI
team's work (an agent run is its author) is held to ``strict`` and passes only with a
``pass`` verdict, no blocking or major issue and a score of at least ``STRICT_SCORE``; a
person's own work is reviewed ``moderate``ly: only a blocking issue (or a rejection) fails
it, and everything else is advice. Approving needs every reviewer's newest review of the
version passed, and none still to read it (``qa.approvable``).

The production workflows run the team on what the AI writes and send a failed review back
to the writer with the problems, cycle after cycle. Any other draft gets a ``QaTeamRun``
(the ``QaTeam`` workflow): a person asks, or it starts by itself when a person sends their
own version to QA or the AI changes a version for its notes. ``fixes`` turns a review's
findings into notes on the draft in the person's name (a suggested change where the exact
words are known, else a comment), and can have the AI note editor handle them at once, so
a version is improved in a few clicks; people still decide on every version.
"""

from datetime import UTC, datetime
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import CopyClaim, CriticRequest, CriticReview, NoteField
from mos.agents.models import AgentExecution
from mos.agents.registry import registry
from mos.audience.models import AudienceSegment
from mos.audit import service as audit
from mos.brand.service import brand_rules
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import (
    adaptations,
    brand_card,
    claims,
    draft_notes,
    formats,
    master,
    note_runs,
    qa,
)
from mos.creative import read_aloud as aloud
from mos.creative.models import (
    NOTE_SUBJECTS,
    OPEN_QA_TEAM_RUN,
    AssetVersion,
    ChannelAdaptation,
    ContentBrief,
    DraftNote,
    DraftNoteRun,
    MasterContent,
    QaReview,
    QaTeamRun,
)
from mos.objectives.models import BusinessObjective
from mos.outbox import service as outbox
from mos.tenancy.models import Brand

GUARDIAN: Final = "d5.brand_guardian"
CRITIC: Final = "d5.content_critic"
# In the order they read a version.
TEAM: Final = (GUARDIAN, CRITIC)
CRITIC_CONTRACT: Final = "qa.critic_review@1"
STRICT_SCORE: Final = 85
REQUESTED: Final = "creative.qa_team_requested"
# Copy fields that are spoken, whatever the format.
SPOKEN_FIELDS: Final = ("script", "voiceover", "voice_over", "voice", "narration")
MAX_MEDIA: Final = 10
MAX_FIXES: Final = 20
Strictness = Literal["strict", "moderate"]
MadeBy = Literal["ai_team", "person"]
Version = MasterContent | ChannelAdaptation


def active(agent_id: str) -> bool:
    """Whether the reviewer has an active version (it needs a passing evaluation)."""
    return registry().get(agent_id) is not None


def team() -> list[str]:
    """The reviewers that can read a version now, in order."""
    return [a for a in TEAM if active(a)]


def made_by(version: Version) -> MadeBy:
    return "ai_team" if version.author_type == "agent" else "person"


def strictness(version: Version) -> Strictness:
    """Strict on the AI team's work, moderate on a person's own."""
    return "strict" if made_by(version) == "ai_team" else "moderate"


def critic_passed(review: CriticReview, how: Strictness) -> bool:
    """Whether a critic's review lets the version go on to a person."""
    if review.verdict == "reject" or any(i.severity == "blocking" for i in review.issues):
        return False
    if how == "moderate":
        return True
    return (
        review.verdict == "pass"
        and review.score >= STRICT_SCORE
        and not any(i.severity == "major" for i in review.issues)
    )


async def next_reviewer(session: AsyncSession, subject_type: str, subject_id: UUID) -> str | None:
    """The first active reviewer that has not reviewed the version yet."""
    done = await qa.ai_outcomes(session, subject_type, subject_id)
    return next((a for a in team() if a not in done), None)


def task_key(agent_id: str, of: object) -> str:
    """A reviewer's task key in a workflow instance (``review-…`` for the guardian, as
    before, ``critique-…`` for the critic)."""
    return f"{'critique' if agent_id == CRITIC else 'review'}-{of}"


def reads_aloud(version: Version) -> bool:
    """Whether the text will be spoken: a spoken field, or a format that is only video."""
    if not isinstance(version, ChannelAdaptation):
        return False
    if any(name in SPOKEN_FIELDS for name in version.copy):
        return True
    found = formats.limits(version.channel, version.format)
    return found is not None and found.videos is not None and found.images is None


def _limits(version: Version) -> dict[str, formats.TextLimit]:
    if not isinstance(version, ChannelAdaptation):
        return {}
    found = formats.limits(version.channel, version.format)
    return {} if found is None else {t.field: t for t in found.texts}


async def _media(session: AsyncSession, version: Version) -> list[str]:
    """What each picture or video shown with an adaptation is, as its file says."""
    if not isinstance(version, ChannelAdaptation) or not version.asset_version_ids:
        return []
    rows = await session.scalars(
        select(AssetVersion).where(
            AssetVersion.brand_id == version.brand_id,
            AssetVersion.id.in_(version.asset_version_ids),
        )
    )
    by_id = {r.id: r for r in rows}
    out: list[str] = []
    for i, version_id in enumerate(version.asset_version_ids[:MAX_MEDIA]):
        row = by_id.get(version_id)
        if row is None:
            continue
        kind = (row.detected_type or row.declared_type).partition("/")[0]
        line = f"{i + 1}. {kind} {row.filename}"
        if row.width and row.height:
            line += f", {row.width}x{row.height}"
        if row.duration_ms:
            line += f", {row.duration_ms / 1000:.0f} s"
        made = row.generation or {}
        prompt = made.get("prompt") or (made.get("inputs") or {}).get("prompt")
        if isinstance(prompt, str) and prompt:
            line += f", made from: {prompt}"
        texts = made.get("texts")
        if isinstance(texts, dict) and texts:
            line += ", text on it: " + "; ".join(str(v) for v in texts.values())
        out.append(line[:1_000])
    return out


async def critic_request(
    session: AsyncSession, brand_id: UUID, subject_type: str, subject_id: UUID
) -> CriticRequest:
    """What the content critic reads for the version: its texts by field with their limits,
    what it is and who made it, the claims, guidelines, audience, objective and pictures,
    and the words a voice can read two ways when it will be spoken. Refused unless its QA
    checks passed."""
    version = await draft_notes.version_of(session, brand_id, subject_type, subject_id)
    await qa.require_checks_passed(session, subject_type, version.id)
    brand = await session.get(Brand, brand_id)
    brief = await session.get(ContentBrief, version.brief_id)
    if brand is None or brief is None:
        raise not_found("brief")
    source: MasterContent | None = (
        version
        if isinstance(version, MasterContent)
        else await session.get(MasterContent, version.master_content_id)
    )
    named = await claims.by_id(session, set(source.claim_ids if source else []))
    guidelines, banned = await brand_rules(session, brand_id)
    # The brand card (ADR-031) leads: position, personality, main and niche customers.
    card = await brand_card.load(session, brand_id)
    if card.text is not None:
        guidelines = [f"brand_style: {card.text}", *guidelines]
    limits = _limits(version)
    fields = []
    for name, text in draft_notes.texts_of(version).items():
        limit = limits.get(name.partition("[")[0])
        fields.append(
            NoteField(
                name=name,
                text=text[:20_000],
                max_length=limit.max_length if limit else None,
                counting=limit.counting if limit else "characters",
            )
        )
    objective = await session.get(BusinessObjective, brief.objective_id)
    segment = (
        None
        if brief.audience_segment_id is None
        else await session.get(AudienceSegment, brief.audience_segment_id)
    )
    audience = None
    if segment is not None:
        audience = segment.name + (f": {segment.description}" if segment.description else "")
    spoken = reads_aloud(version)
    content = (
        f"{version.channel} {version.format}"
        if isinstance(version, ChannelAdaptation)
        else "master content"
    )
    return CriticRequest(
        brand_name=brand.name[:200],
        language=brand.default_language,
        content=content[:80],
        made_by=made_by(version),
        strictness=strictness(version),
        fields=fields[:60],
        claims=[
            CopyClaim(
                claim_id=c.id,
                text=(
                    c.claim_text + (f" Required disclosure: {c.disclosure}" if c.disclosure else "")
                )[:2_000],
            )
            for c in named.values()
            if c.brand_id == brand_id
        ][:20],
        guidelines=[g[:2_000] for g in guidelines][:100],
        brand_look=card.look,
        avoid=[t[:200] for t in [*banned, *([card.avoid] if card.avoid else [])]][:30],
        audience=None if audience is None else audience[:1_000],
        objective=(objective.name if objective is not None else brief.kpi_key)[:200],
        media=await _media(session, version),
        read_aloud=spoken,
        two_readings=aloud.found(f.text for f in fields) if spoken else [],
    )


async def request_for(
    session: AsyncSession, brand_id: UUID, subject_type: str, subject_id: UUID, agent_id: str
) -> BaseModel:
    """What the reviewer reads for the version."""
    if agent_id == GUARDIAN:
        return await qa.ai_request(session, brand_id, subject_type, subject_id)
    if agent_id == CRITIC:
        return await critic_request(session, brand_id, subject_type, subject_id)
    raise ValueError(f"{agent_id} is not on the QA team")


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    subject_type: str,
    subject_id: UUID,
    execution_id: UUID,
) -> QaReview:
    """Keeps a reviewer's verdict on the version, read from its stored run, as its AI
    review; the same run again finds the review it made."""
    run = await session.get(AgentExecution, execution_id)
    if run is None or run.brand_id != brand_id:
        raise not_found("agent execution")
    if run.agent_id == CRITIC:
        return await record_critic(session, ctx, brand_id, subject_type, subject_id, run)
    return await qa.record_ai(session, ctx, brand_id, subject_type, subject_id, execution_id)


def _finding(issue: Any) -> dict[str, Any]:
    suggestion = issue.replacement if issue.replacement is not None else issue.advice
    return {
        "field": issue.field or "content",
        "rule": f"{issue.lens}: {issue.problem}"[:500],
        "excerpt": issue.quote,
        "severity": issue.severity,
        "suggestion": suggestion,
        "lens": issue.lens,
        "problem": issue.problem,
        "replacement": issue.replacement,
        "advice": issue.advice,
    }


async def record_critic(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    subject_type: str,
    subject_id: UUID,
    run: AgentExecution,
) -> QaReview:
    """Keeps the content critic's review: passed or failed as ``critic_passed`` decides for
    the version's author, every issue a finding with its fix."""
    existing = await session.scalar(select(QaReview).where(QaReview.agent_execution_id == run.id))
    if existing is not None:
        return existing
    version = await draft_notes.version_of(session, brand_id, subject_type, subject_id)
    if run.status != "succeeded" or run.output_contract != CRITIC_CONTRACT or run.output is None:
        raise ProblemError(422, "not_a_review", "the run gave no review")
    await qa.require_checks_passed(session, subject_type, version.id)
    review = CriticReview.model_validate(run.output)
    how = strictness(version)
    outcome = "passed" if critic_passed(review, how) else "failed"
    check = {
        "check": run.agent_id,
        "version": run.agent_version,
        "outcome": outcome,
        "verdict": review.verdict,
        "confidence": review.confidence,
        "score": review.score,
        "strictness": how,
        "made_by": made_by(version),
        "strengths": list(review.strengths),
        "findings": [_finding(i) for i in review.issues],
    }
    column = "master_content_id" if subject_type == "master_content" else "channel_adaptation_id"
    row = QaReview(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        subject_type=subject_type,
        stage=qa.AI_STAGE,
        outcome=outcome,
        checks=[check],
        check_versions=[f"{run.agent_id}@{run.agent_version}"],
        requested_by_type="agent",
        requested_by_id=run.id,
        agent_execution_id=run.id,
        **{column: version.id},
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"qa_review.{outcome}",
        "qa_review",
        row.id,
        {
            "brand_id": str(brand_id),
            "subject_type": subject_type,
            "subject_id": str(version.id),
            "version": version.version,
            "stage": qa.AI_STAGE,
            "verdict": review.verdict,
            "score": review.score,
            "strictness": how,
            "agent_execution_id": str(run.id),
        },
    )
    return row


# --- A QA team run on any draft (Q.1.3) -----------------------------------------------------


async def runs(
    session: AsyncSession, brand_id: UUID, subject_type: str, subject_id: UUID, limit: int = 5
) -> list[QaTeamRun]:
    """The team's runs on a version, newest first; 404 for a version of another brand."""
    version = await draft_notes.version_of(session, brand_id, subject_type, subject_id)
    rows = await session.scalars(
        select(QaTeamRun)
        .where(QaTeamRun.brand_id == brand_id, QaTeamRun.version_id == version.id)
        .order_by(QaTeamRun.created_at.desc(), QaTeamRun.id.desc())
        .limit(limit)
    )
    return list(rows)


async def latest(session: AsyncSession, version: Version) -> QaTeamRun | None:
    return await session.scalar(
        select(QaTeamRun)
        .where(QaTeamRun.brand_id == version.brand_id, QaTeamRun.version_id == version.id)
        .order_by(QaTeamRun.created_at.desc(), QaTeamRun.id.desc())
        .limit(1)
    )


async def _open(
    session: AsyncSession,
    ctx: OrgContext,
    version: Version,
    subject_type: str,
    *,
    requested_by: UUID,
    trigger: str,
) -> QaTeamRun:
    reviewers = team()
    if not reviewers:
        raise ProblemError(409, "qa_team_unavailable", "no AI reviewer is switched on yet")
    if version.status not in draft_notes.OPEN_VERSION:
        raise ProblemError(
            409,
            "version_closed",
            "the QA team reviews a version still being written or checked",
            {"status": version.status},
        )
    busy = await latest(session, version)
    if busy is not None and busy.status in OPEN_QA_TEAM_RUN:
        return busy
    row = QaTeamRun(
        organization_id=ctx.org_id,
        brand_id=version.brand_id,
        subject_type=subject_type,
        version_id=version.id,
        reviewers=reviewers,
        trigger=trigger,
        status="requested",
        requested_by=requested_by,
        outcome={},
    )
    session.add(row)
    await session.flush()
    data = {
        "brand_id": str(version.brand_id),
        "subject_type": subject_type,
        "subject_id": str(version.id),
        "trigger": trigger,
        "reviewers": reviewers,
    }
    await audit.record(session, ctx, "qa_team_run.requested", "qa_team_run", row.id, data)
    await outbox.emit(
        session, ctx, REQUESTED, "qa_team_run", row.id, data, brand_id=version.brand_id
    )
    return row


async def ask(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, subject_type: str, subject_id: UUID
) -> QaTeamRun:
    """A person who may write or approve asks the QA team to review a draft version (again,
    for example after the guidelines changed). An open run on it is returned as it is."""
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks the QA team")
    if not any(p in ctx.permissions for p in (draft_notes.WRITE, draft_notes.APPROVE)):
        raise ProblemError(403, "forbidden", f"needs {draft_notes.WRITE} or {draft_notes.APPROVE}")
    version = await draft_notes.version_of(session, brand_id, subject_type, subject_id, lock=True)
    return await _open(
        session, ctx, version, subject_type, requested_by=ctx.actor_id, trigger="asked"
    )


async def after_sent_to_qa(session: AsyncSession, ctx: OrgContext, version: Version) -> None:
    """A person sent their own version to QA: the team reviews it, when it can. Versions an
    agent wrote are reviewed in their own workflow."""
    if ctx.actor_type != "user" or ctx.actor_id is None or version.author_type != "user":
        return
    if not team() or version.status != "in_qa":
        return
    subject_type = "master_content" if isinstance(version, MasterContent) else "channel_adaptation"
    await _open(
        session, ctx, version, subject_type, requested_by=ctx.actor_id, trigger="sent_to_qa"
    )


async def after_notes(session: AsyncSession, ctx: OrgContext, note_run: DraftNoteRun) -> None:
    """The AI changed a version for its notes: the team reviews the new version, for the
    person who asked."""
    if note_run.result_version_id is None or not team():
        return
    version = await draft_notes.version_of(
        session, note_run.brand_id, note_run.subject_type, note_run.result_version_id
    )
    if version.status not in draft_notes.OPEN_VERSION:
        return
    await _open(
        session,
        ctx,
        version,
        note_run.subject_type,
        requested_by=note_run.requested_by,
        trigger="ai_notes",
    )


async def _locked(session: AsyncSession, run_id: UUID) -> QaTeamRun:
    row = await session.get(QaTeamRun, run_id, with_for_update=True)
    if row is None:
        raise not_found("QA team run")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, run_id: UUID, instance_id: UUID
) -> QaTeamRun:
    """The workflow started: the checks run again on the version. When they fail, or the
    version is no longer open, the run ends there."""
    row = await _locked(session, run_id)
    if row.status != "requested":
        return row
    row.status, row.workflow_instance_id = "working", instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "qa_team_run.started",
        "qa_team_run",
        row.id,
        {"workflow_instance_id": str(instance_id)},
    )
    version = await draft_notes.version_of(session, row.brand_id, row.subject_type, row.version_id)
    if version.status not in draft_notes.OPEN_VERSION:
        return await finish(session, ctx, row.id, reason="the version was decided on meanwhile")
    checked = await qa.review(session, ctx, row.brand_id, row.subject_type, version.id, rerun=True)
    row.outcome = {**row.outcome, "checks": checked.outcome}
    await session.flush()
    if checked.outcome != "passed":
        return await finish(
            session, ctx, row.id, reason="the checks found problems: fix those first"
        )
    return row


def pending(row: QaTeamRun) -> str | None:
    """The next reviewer of the run that has not read the version yet."""
    return next((a for a in row.reviewers if a not in row.outcome), None)


async def reviewed(
    session: AsyncSession,
    ctx: OrgContext,
    run_id: UUID,
    agent_id: str,
    execution_id: UUID | None,
    why: str | None = None,
) -> QaTeamRun:
    """Keeps one reviewer's verdict (or that it could not read the version: ``skipped``)."""
    row = await _locked(session, run_id)
    if row.status != "working" or agent_id in row.outcome:
        return row
    if execution_id is None:
        result: dict[str, Any] = {"outcome": "skipped", "why": (why or "")[:500]}
    else:
        review = await record(
            session, ctx, row.brand_id, row.subject_type, row.version_id, execution_id
        )
        result = {"outcome": review.outcome, "review_id": str(review.id)}
    row.outcome = {**row.outcome, agent_id: result}
    await session.flush()
    return row


async def finish(
    session: AsyncSession,
    ctx: OrgContext,
    run_id: UUID,
    *,
    reason: str | None = None,
    failed: bool = False,
) -> QaTeamRun:
    row = await _locked(session, run_id)
    if row.status not in OPEN_QA_TEAM_RUN:
        return row
    row.status = "failed" if failed else "done"
    row.reason = None if reason is None else reason[:1_000]
    row.finished_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"qa_team_run.{row.status}",
        "qa_team_run",
        row.id,
        {"outcome": row.outcome, "reason": row.reason},
    )
    return row


# --- Fixing what the team found (Q.1.4) -----------------------------------------------------


async def _review(session: AsyncSession, brand_id: UUID, review_id: UUID) -> QaReview:
    row = await session.get(QaReview, review_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("QA review")
    # The QA team's reviews, and the rule checks of a main or channel version (owner ask: a
    # figure the checks refuse is the most common problem, so it is fixed in a click too).
    if row.stage not in (qa.AI_STAGE, "draft") or row.subject_type not in NOTE_SUBJECTS:
        raise ProblemError(
            422, "not_a_team_review", "only a version's checks or AI reviews are fixed here"
        )
    return row


def _subject_id(review: QaReview) -> UUID:
    found = review.master_content_id or review.channel_adaptation_id
    if found is None:
        raise not_found("version")
    return found


async def fixes(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    review_id: UUID,
    *,
    findings: list[int] | None,
    ai: bool,
    now: datetime,
) -> tuple[Version, list[DraftNote], DraftNoteRun | None]:
    """Turns findings of an AI review or of the rule checks (all, or the ones given by
    position) into notes on the version in the person's name: a suggested change where the
    exact words are in their field once, else a comment. With ``ai``, the version is taken
    back to draft when it is in QA and the AI note editor is asked to handle every open note
    at once. A finding already open as the same note is not added twice."""
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person turns findings into notes")
    needed = (draft_notes.WRITE,) if ai else (draft_notes.WRITE, draft_notes.APPROVE)
    if not any(p in ctx.permissions for p in needed):
        raise ProblemError(403, "forbidden", f"needs {' or '.join(needed)}")
    if ai and not note_runs.editor_active():
        raise ProblemError(409, "editor_unavailable", "the AI note editor is not switched on yet")
    review = await _review(session, brand_id, review_id)
    subject_type = review.subject_type
    version = await draft_notes.version_of(session, brand_id, subject_type, _subject_id(review))
    every = [f for c in review.checks for f in c.get("findings", [])]
    chosen = every if findings is None else [every[i] for i in findings if 0 <= i < len(every)]
    if not chosen:
        raise ProblemError(422, "no_findings", "choose at least one finding to fix")
    if ai and version.status == "in_qa":
        # No reviewer wrote this; the page shows it as why the version went back to draft
        # (apps/web/lib/qa-words.ts FIX_NOTE).
        why = "Sent to the AI writer to fix what the checks found"
        if isinstance(version, MasterContent):
            version = await master.move(
                session, ctx, brand_id, version.id, target="draft", note=why, now=now
            )
        else:
            version = await adaptations.move(
                session, ctx, brand_id, version.id, target="draft", note=why, now=now
            )
    texts = draft_notes.texts_of(version)
    fallback = next(iter(texts), None)
    if fallback is None:
        raise ProblemError(422, "no_text", "the version has no text to note")
    open_notes = [n for n in await draft_notes.listed(session, version) if n.status == "open"]
    seen = {(n.field, n.quote, n.replacement, n.body) for n in open_notes}
    added: list[DraftNote] = []
    for f in chosen[:MAX_FIXES]:
        field = f.get("field") if f.get("field") in texts else fallback
        # Only the critic gives replacement text; the guardian's suggestions are advice.
        quote, replacement = f.get("excerpt"), f.get("replacement")
        if quote and replacement and replacement != quote and texts[field].count(quote) == 1:
            key: tuple[Any, ...] = (field, quote, replacement, None)
            if key in seen:
                continue
            note = await draft_notes.add(
                session, ctx, brand_id, subject_type, version.id,
                field=field, kind="suggestion", quote=quote, replacement=replacement,
            )  # fmt: skip
        else:
            body = str(f.get("problem") or f.get("rule") or "")
            if f.get("advice") or f.get("suggestion"):
                body += f" Suggestion: {f.get('advice') or f.get('suggestion')}"
            body = body.strip()[:2_000]
            key = (field, quote if quote and quote in texts[field] else None, None, body)
            if not body or key in seen:
                continue
            note = await draft_notes.add(
                session, ctx, brand_id, subject_type, version.id,
                field=field, kind="comment", quote=key[1], body=body,
            )  # fmt: skip
        seen.add(key)
        added.append(note)
    run = None
    if ai:
        run = await note_runs.ask(session, ctx, brand_id, subject_type, version.id)
    await audit.record(
        session,
        ctx,
        "qa_review.fixes_noted",
        "qa_review",
        review.id,
        {"notes": [str(n.id) for n in added], "ai": ai},
    )
    return version, added, run
