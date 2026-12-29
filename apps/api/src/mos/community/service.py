"""The community inbox (backlog 5.6.1, part 1): comments on the brand's posts.

Comments arrive only from a platform sync (read-only; nothing is said at the platform), are
kept once per account and platform comment id, and point at our publication of the post when
there is one. A comment that names an always-human topic is escalated by a rule
(``escalation_terms@1``) as it arrives. People then mark comments handled, dismissed or
escalated, and may set the category. Nothing here replies: replies are ``community.reply``
actions through the Action Gateway (5.6.2).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, literal, select, union_all
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community import messages
from mos.community.escalation import escalation
from mos.community.models import CATEGORIES, MAX_TEXT, STATUSES, CommunityComment
from mos.connectors.sdk import CommentDraft
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox
from mos.publishing.models import Publication

# What a person can set. ``new`` puts a comment back in the queue.
DECISIONS = STATUSES
# Waiting for someone: what the inbox shows first and the home page counts.
WAITING = ("new", "escalated")


@dataclass(frozen=True)
class Ingested:
    new: int
    known: int
    escalated: int
    # The platform ids of the comments kept for the first time, and their rows.
    added: dict[str, UUID] = field(default_factory=dict)


# Comments kept per INSERT statement (see ingest).
INSERT_BATCH = 1000


def _clip(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


async def ingest(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    sync_run_id: UUID,
    comments: Sequence[CommentDraft],
) -> Ingested:
    """Keep the comments a sync read. A comment read again is left as it is (with what people
    decided about it); the platform's own edits are not tracked yet."""
    if not comments:
        return Ingested(0, 0, 0)
    refs = sorted({c.post_ref for c in comments})
    publications = {
        ref: pid
        for ref, pid in await session.execute(
            select(Publication.external_id, Publication.id).where(
                Publication.brand_id == account.brand_id,
                Publication.integration_account_id == account.id,
                Publication.external_id.in_(refs),
            )
        )
    }
    rows: list[dict[str, Any]] = []
    for c in comments:
        match = escalation(c.text)
        rows.append(
            {
                "id": uuid7(),
                "organization_id": ctx.org_id,
                "brand_id": account.brand_id,
                "integration_account_id": account.id,
                "channel": c.channel or account.channel,
                "post_ref": c.post_ref,
                "publication_id": publications.get(c.post_ref),
                "platform_comment_id": c.platform_comment_id,
                "parent_ref": c.parent_ref,
                "author_ref": c.author_ref,
                "author_name": _clip(c.author_name, 200),
                "text": _clip(c.text, MAX_TEXT),
                "commented_at": c.commented_at,
                "sync_run_id": sync_run_id,
                "data_realm": account.data_realm,
                "category": "escalate" if match else None,
                "categorized_by": "rule" if match else None,
                "escalated_because": match.because() if match else None,
                "status": "escalated" if match else "new",
            }
        )
    # One statement per batch: Postgres takes at most 32,767 values in one statement, which
    # a busy account's sync (about 1,700 comments of 19 columns) would pass.
    added: list[Any] = []
    for start in range(0, len(rows), INSERT_BATCH):
        statement = (
            insert(CommunityComment)
            .values(rows[start : start + INSERT_BATCH])
            .on_conflict_do_nothing(
                index_elements=[
                    CommunityComment.integration_account_id,
                    CommunityComment.platform_comment_id,
                ]
            )
            .returning(
                CommunityComment.id, CommunityComment.status, CommunityComment.platform_comment_id
            )
        )
        added.extend(await session.execute(statement))
    escalated = [str(cid) for cid, status, _ in added if status == "escalated"]
    result = Ingested(
        len(added),
        len(rows) - len(added),
        len(escalated),
        {ref: cid for cid, _, ref in added},
    )
    if added:
        data = {
            "integration_account_id": str(account.id),
            "sync_run_id": str(sync_run_id),
            "new": result.new,
            "known": result.known,
            "escalated": escalated,
        }
        await audit.record(
            session, ctx, "community.comments.ingested", "sync_run", sync_run_id, data
        )
        await outbox.emit(
            session,
            ctx,
            "community.comments.ingested",
            "sync_run",
            sync_run_id,
            data,
            brand_id=account.brand_id,
        )
        if len(escalated) < len(added):
            # First Hello answers new comments at once where the brand has it on.
            from mos.community import first_hello  # here: it imports this module

            await first_hello.consider(session, ctx, account.brand_id)
    return result


async def get(session: AsyncSession, brand_id: UUID, comment_id: UUID) -> CommunityComment:
    row = await session.get(CommunityComment, comment_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("comment")
    return row


# The order of the list without a status: escalated, then new, then the rest.
_RANK = {"escalated": 0, "new": 1}


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str | None = None,
    publication_id: UUID | None = None,
    kind: str | None = None,
    platform: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[CommunityComment]:
    """Escalated first, then new, then the rest; newest first within each. ``limit`` and
    ``offset`` page through that order. ``kind`` narrows to comments or private messages
    (``messages``), ``platform`` to Instagram's or Facebook's."""
    if kind is not None and kind not in ("comments", "messages"):
        raise ProblemError(422, "validation_failed", f"unknown kind {kind!r}")
    if platform is not None and platform not in messages.PLATFORM_CHANNELS:
        raise ProblemError(422, "validation_failed", f"unknown platform {platform!r}")
    if status is not None and status not in STATUSES:
        raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
    newest = (CommunityComment.commented_at.desc(), CommunityComment.id.desc())

    def of(value: str) -> list[Any]:
        where = [CommunityComment.brand_id == brand_id, CommunityComment.status == value]
        if publication_id is not None:
            where.append(CommunityComment.publication_id == publication_id)
        if kind is not None:
            private = CommunityComment.channel.in_(messages.PRIVATE_CHANNELS)
            where.append(private if kind == "messages" else ~private)
        if platform is not None:
            where.append(CommunityComment.channel.in_(messages.PLATFORM_CHANNELS[platform]))
        return where

    if status is not None:
        query = select(CommunityComment).where(*of(status))
        return list(await session.scalars(query.order_by(*newest).limit(limit).offset(offset)))
    # One branch per status, each read newest first from ix_community_comment_status_time
    # and cut at the page's end, then merged in rank order: sorting every comment of a
    # busy brand by a CASE before the limit read them all.
    end = offset + limit
    branches = [
        select(
            CommunityComment.id,
            literal(_RANK.get(value, 2)).label("rank"),
            CommunityComment.commented_at,
        )
        .where(*of(value))
        .order_by(*newest)
        .limit(end)
        for value in STATUSES
    ]
    merged = union_all(*branches).subquery()
    query = (
        select(CommunityComment)
        .join(merged, merged.c.id == CommunityComment.id)
        .order_by(merged.c.rank, merged.c.commented_at.desc(), merged.c.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(await session.scalars(query))


async def waiting(session: AsyncSession, brand_id: UUID) -> dict[str, int]:
    """How many comments wait for someone, by status."""
    counts = dict.fromkeys(WAITING, 0)
    for status, n in await session.execute(
        select(CommunityComment.status, func.count())
        .where(CommunityComment.brand_id == brand_id, CommunityComment.status.in_(WAITING))
        .group_by(CommunityComment.status)
    ):
        counts[status] = n
    return counts


# Why a comment a person sent to a person needs one (no rule found anything in it).
BY_PERSON = "A teammate sent it to a person."


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    comment_id: UUID,
    *,
    status: str,
    category: str | None = None,
    note: str | None = None,
) -> CommunityComment:
    """A person's call on a comment: handled, dismissed, escalated or back to new, with the
    category if they set one. An escalation the rule made stays on record."""
    if status not in DECISIONS:
        raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
    if category is not None and category not in CATEGORIES:
        raise ProblemError(422, "validation_failed", f"unknown category {category!r}")
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person decides about a comment")
    row = await session.get(CommunityComment, comment_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("comment")
    before = {"status": row.status, "category": row.category}
    if status == "escalated" and row.status != "escalated" and row.escalated_because is None:
        # Say why it needs a person, so no page claims a rule found a topic in it.
        row.escalated_because = BY_PERSON
    row.status = status
    # Only a change is a person's call: sending the same category back keeps who set it.
    if category is not None and category != row.category:
        row.category = category
        row.categorized_by = "person"
    if note is not None:
        row.note = note.strip()[:1000] or None
    row.decided_by = ctx.user_id
    row.decided_at = datetime.now(UTC)
    await session.flush()
    data = {
        "before": before,
        "status": row.status,
        "category": row.category,
        "categorized_by": row.categorized_by,
        "note": row.note,
    }
    await audit.record(session, ctx, "community.comment.decided", "community_comment", row.id, data)
    await outbox.emit(
        session,
        ctx,
        "community.comment.decided",
        "community_comment",
        row.id,
        data,
        brand_id=brand_id,
    )
    return row
