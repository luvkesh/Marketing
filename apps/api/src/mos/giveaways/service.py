"""Lucky Draw: run a giveaway on one of the brand's posts and draw a fair winner.

What the platforms and Indian law ask of a giveaway is built in (sources and the date read
are in docs/GIVEAWAYS.md):

- Free entry, no purchase: a draw people pay or must buy to enter is a lottery (Lotteries
  (Regulation) Act 1998) and a contest run to promote sales can be an unfair trade practice
  (Consumer Protection Act 2019, s. 2(47)(iii)). Entry is a comment and nothing else; no
  rule here can ask for a purchase, a payment, a like or a share.
- Results are published: the public record shows the winners, the entries (names
  shortened) and everything needed to work the draw out again; withholding results is an
  unfair trade practice under the same section.
- Instagram: each entrant releases Instagram and the promotion says it is not sponsored,
  endorsed or administered by, or associated with, Instagram; no inaccurate tagging. A rule
  asking entrants to mention friends is allowed there.
- Facebook (Meta's Pages, Groups and Events policies): the same release and
  acknowledgement, and a promotion must not require or reward sharing, reposting or tagging
  others, so asking for mentions is refused on Facebook.
- Tax: prizes worth more than ₹10,000 have tax deducted at source (30%, Income-tax Act 2025
  s. 393(3), before 1 April 2026 s. 194B), on the market value of a prize in kind, paid
  before the prize is handed over. The rules say who pays it.

The rules text is written when the giveaway is made and never changes; so is the hash of the
secret the draw will use. The draw needs the post's comments read after entries closed.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.models import CommunityComment
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.money import CurrencyCode, format_minor
from mos.creative.models import AssetVersion, ChannelAdaptation
from mos.giveaways import draw
from mos.giveaways.models import MAX_EXCLUDED, MAX_WINNERS, Giveaway, GiveawayEntry, GiveawayPick
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import SyncRun
from mos.publishing.models import Publication
from mos.tenancy.models import Brand

PLATFORMS: Final = {"instagram": "Instagram", "facebook": "Facebook"}
MAX_DAYS: Final = 90
TDS_THRESHOLD_MINOR: Final = 1_000_000  # ₹10,000 in paise
MAX_ENTRIES: Final = 50_000


class GiveawayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    prize: str = Field(min_length=1, max_length=300, description="What the winner gets.")
    prize_value_minor: int | None = Field(
        default=None, ge=0, le=10**12, description="What the prize is worth (market value)."
    )
    currency: CurrencyCode = "INR"
    winners: int = Field(default=1, ge=1, le=MAX_WINNERS)
    publication_id: UUID
    opens_at: AwareDatetime
    closes_at: AwareDatetime
    keyword: str | None = Field(default=None, max_length=40)
    min_mentions: int = Field(default=0, ge=0, le=3)
    excluded: list[str] = Field(default_factory=list, max_length=MAX_EXCLUDED)
    min_age: int = Field(default=18, ge=13, le=25)
    residency: str = Field(default="India", min_length=2, max_length=100)
    claim_days: int = Field(default=7, ge=1, le=30)
    tax_paid_by: Literal["brand", "winner"] = "brand"

    @field_validator("title", "prize", "residency")
    @classmethod
    def _words(cls, v: str) -> str:
        text = " ".join(v.split())
        if not text:
            raise ValueError("write something here")
        return text

    @field_validator("keyword")
    @classmethod
    def _keyword(cls, v: str | None) -> str | None:
        text = " ".join((v or "").split())
        return text or None

    @field_validator("excluded")
    @classmethod
    def _excluded(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for x in v:
            handle = x.strip().lstrip("@")[:200]
            if handle and handle not in out:
                out.append(handle)
        return out


def _when(at: datetime, zone: str) -> str:
    local = at.astimezone(ZoneInfo(zone))
    place = "India" if zone in ("Asia/Kolkata", "Asia/Calcutta") else zone.rsplit("/", 1)[-1]
    return f"{local.day} {local:%B %Y, %H:%M} ({place.replace('_', ' ')} time)"


def rules_text(g: Giveaway, brand: str, record_url: str) -> str:
    """The official rules, as entrants read them. Written once, when the giveaway is made."""
    platform = PLATFORMS[g.channel]
    how = "Comment on the post"
    if g.keyword:
        how += f" with the word “{g.keyword}”"
    if g.min_mentions:
        friends = "friend" if g.min_mentions == 1 else "friends"
        how += (
            f" and mention {g.min_mentions} {friends} who would enjoy it (mention real people only)"
        )
    value = (
        f" (worth {format_minor(g.prize_value_minor, g.currency)})"
        if g.prize_value_minor is not None
        else ""
    )
    winners = "one winner" if g.winners == 1 else f"{g.winners} winners"
    lines = [
        f"{g.title}: official rules",
        f"Run by {brand}.",
        f"Prize: {g.prize}{value}, for {winners}. The prize cannot be swapped for cash.",
        f"How to enter: {how}. Entries open {_when(g.opens_at, g.timezone)} and close "
        f"{_when(g.closes_at, g.timezone)}.",
        "Entry is free. No purchase or payment is needed, and buying anything does not "
        "improve your chances.",
        f"Who can enter: people aged {g.min_age} or over who live in {g.residency}. "
        f"{brand}'s own accounts and staff cannot win. One entry per person: further "
        "comments do not add chances.",
        f"How the winner is picked: a random draw after entries close, from every comment "
        f"that follows these rules. The draw can be checked by anyone: before entries "
        f"opened we published the fingerprint {g.seed_hash} of the secret it uses, and the "
        f"secret, the list of entries and the result are published at {record_url}.",
        f"Winners are told by a reply to their comment and must answer within "
        f"{g.claim_days} days and show they meet these rules; otherwise a new winner is "
        "drawn the same way, and that is on the record too.",
    ]
    if g.prize_value_minor is not None and g.currency == "INR":
        if g.prize_value_minor > TDS_THRESHOLD_MINOR:
            payer = (
                f"{brand} pays this tax"
                if g.tax_paid_by == "brand"
                else "The winner pays this tax before the prize is handed over"
            )
            lines.append(
                "Tax: prizes worth more than ₹10,000 have tax deducted at source under the "
                f"Income-tax Act, 2025. {payer}."
            )
    elif g.prize_value_minor is not None:
        lines.append("Any tax due on the prize in the winner's country is the winner's to pay.")
    lines.append(
        f"By entering, you release {platform} from any claim about this giveaway. It is not "
        f"sponsored, endorsed or administered by, or associated with, {platform} or Meta."
    )
    lines.append(
        f"Questions: write to {brand} on {platform}. The winners are named at {record_url}."
    )
    return "\n".join(lines)


async def get(session: AsyncSession, brand_id: UUID, giveaway_id: UUID) -> Giveaway:
    row = await session.scalar(
        select(Giveaway).where(Giveaway.brand_id == brand_id, Giveaway.id == giveaway_id)
    )
    if row is None:
        raise not_found("giveaway")
    return row


async def listed(session: AsyncSession, brand_id: UUID) -> list[Giveaway]:
    return list(
        await session.scalars(
            select(Giveaway)
            .where(Giveaway.brand_id == brand_id)
            .order_by(Giveaway.created_at.desc(), Giveaway.id.desc())
            .limit(200)
        )
    )


async def posts(session: AsyncSession, brand_id: UUID) -> list[Publication]:
    """The brand's published Instagram and Facebook posts a giveaway can run on."""
    return list(
        await session.scalars(
            select(Publication)
            .where(
                Publication.brand_id == brand_id,
                Publication.channel.in_(PLATFORMS),
                Publication.status.in_(("published", "posted_by_person")),
                Publication.external_id.is_not(None),
                Publication.integration_account_id.is_not(None),
            )
            .order_by(Publication.published_at.desc().nulls_last(), Publication.id.desc())
            .limit(50)
        )
    )


async def pictures(session: AsyncSession, publication_ids: list[UUID]) -> dict[UUID, UUID]:
    """Each post's first picture: the first image among its adaptation's files, by the
    type the file was found to be. A post with no picture is left out."""
    if not publication_ids:
        return {}
    rows = (
        await session.execute(
            select(Publication.id, ChannelAdaptation.asset_version_ids)
            .join(ChannelAdaptation, ChannelAdaptation.id == Publication.adaptation_id)
            .where(Publication.id.in_(publication_ids))
        )
    ).all()
    wanted = {v for _, ids in rows for v in ids}
    images = (
        set(
            await session.scalars(
                select(AssetVersion.id).where(
                    AssetVersion.id.in_(wanted),
                    func.coalesce(AssetVersion.detected_type, AssetVersion.declared_type).like(
                        "image/%"
                    ),
                )
            )
        )
        if wanted
        else set()
    )
    out: dict[UUID, UUID] = {}
    for pub_id, ids in rows:
        first = next((v for v in ids if v in images), None)
        if first is not None:
            out[pub_id] = first
    return out


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    body: GiveawayIn,
    *,
    realm: str,
    record_url: Callable[[Giveaway], str],
) -> Giveaway:
    """Opens a giveaway: its rules and the fingerprint of its secret are fixed from now.
    ``record_url`` makes the public record's address from the new row's id."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person runs the brand's giveaways")
    currency = body.currency
    post = await session.scalar(
        select(Publication).where(
            Publication.brand_id == brand_id, Publication.id == body.publication_id
        )
    )
    if (
        post is None
        or post.channel not in PLATFORMS
        or post.status not in ("published", "posted_by_person")
        or post.external_id is None
        or post.integration_account_id is None
    ):
        raise ProblemError(
            422, "unknown_post", "choose one of your published Instagram or Facebook posts"
        )
    if post.channel == "facebook" and body.min_mentions:
        raise ProblemError(
            422,
            "mentions_not_allowed",
            "Facebook does not allow asking people to tag others to enter",
        )
    now = datetime.now(UTC)
    if body.closes_at <= body.opens_at:
        raise ProblemError(422, "validation_failed", "entries must close after they open")
    if body.closes_at <= now:
        raise ProblemError(422, "validation_failed", "entries must close in the future")
    if body.closes_at - body.opens_at > timedelta(days=MAX_DAYS):
        raise ProblemError(422, "validation_failed", f"a giveaway runs at most {MAX_DAYS} days")
    if body.opens_at < now - timedelta(days=30):
        raise ProblemError(422, "validation_failed", "entries opened more than 30 days ago")
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    seed = draw.new_seed()
    row = Giveaway(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        title=body.title,
        prize=body.prize,
        prize_value_minor=body.prize_value_minor,
        currency=currency,
        winners=body.winners,
        publication_id=post.id,
        integration_account_id=post.integration_account_id,
        channel=post.channel,
        post_ref=post.external_id,
        post_url=post.url,
        opens_at=body.opens_at,
        closes_at=body.closes_at,
        timezone=brand.timezone or "Asia/Kolkata",
        keyword=body.keyword,
        min_mentions=body.min_mentions,
        excluded=body.excluded,
        min_age=body.min_age,
        residency=body.residency,
        claim_days=body.claim_days,
        tax_paid_by=body.tax_paid_by,
        rules_text="",
        seed=seed,
        seed_hash=draw.seed_hash(seed),
        status="open",
        data_realm=realm,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    row.rules_text = rules_text(row, brand.name, record_url(row))
    await session.flush()
    await audit.record(
        session,
        ctx,
        "giveaways.opened",
        "giveaway",
        row.id,
        {"publication_id": str(post.id), "winners": row.winners, "seed_hash": row.seed_hash},
    )
    return row


async def cancel(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, giveaway_id: UUID, reason: str
) -> Giveaway:
    row = await get(session, brand_id, giveaway_id)
    if row.status != "open":
        raise ProblemError(409, "giveaway_not_open", "only an open giveaway can be called off")
    text = " ".join(reason.split())[:500]
    if not text:
        raise ProblemError(422, "validation_failed", "say why it is called off")
    row.status, row.cancelled_at, row.cancel_reason = "cancelled", datetime.now(UTC), text
    await session.flush()
    await audit.record(session, ctx, "giveaways.cancelled", "giveaway", row.id, {"reason": text})
    return row


async def comments_read_at(session: AsyncSession, account_id: UUID) -> datetime | None:
    """When the account's platform data was last read successfully."""
    source = await session.scalar(
        select(IntegrationAccount.data_source_id).where(IntegrationAccount.id == account_id)
    )
    if source is None:
        return None
    found: datetime | None = await session.scalar(
        select(func.max(SyncRun.finished_at)).where(
            SyncRun.data_source_id == source, SyncRun.status == "succeeded"
        )
    )
    return found


async def entries(session: AsyncSession, g: Giveaway) -> list[GiveawayEntry]:
    return list(
        await session.scalars(
            select(GiveawayEntry)
            .where(GiveawayEntry.giveaway_id == g.id)
            .order_by(GiveawayEntry.position)
        )
    )


async def picks(session: AsyncSession, g: Giveaway) -> list[GiveawayPick]:
    return list(
        await session.scalars(
            select(GiveawayPick)
            .where(GiveawayPick.giveaway_id == g.id)
            .order_by(GiveawayPick.round)
        )
    )


async def _pick_next(session: AsyncSession, g: Giveaway, round_no: int) -> GiveawayPick | None:
    rows = await entries(session, g)
    taken = {p.entry_id for p in await picks(session, g)}
    left = [e for e in rows if e.id not in taken]
    if not left or g.entries_hash is None:
        return None
    position = draw.pick(g.seed, g.entries_hash, round_no, [e.position for e in left])
    entry = next(e for e in left if e.position == position)
    pick = GiveawayPick(
        organization_id=g.organization_id,
        brand_id=g.brand_id,
        giveaway_id=g.id,
        round=round_no,
        entry_id=entry.id,
        status="picked",
    )
    session.add(pick)
    await session.flush()
    return pick


async def run_draw(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, giveaway_id: UUID
) -> Giveaway:
    """Freezes the entries, reveals the secret and picks the winners. Once only."""
    g = await session.scalar(
        select(Giveaway)
        .where(Giveaway.brand_id == brand_id, Giveaway.id == giveaway_id)
        .with_for_update()
    )
    if g is None:
        raise not_found("giveaway")
    if g.status != "open":
        raise ProblemError(409, "giveaway_not_open", f"the giveaway is {g.status}")
    now = datetime.now(UTC)
    if now < g.closes_at:
        raise ProblemError(409, "entries_still_open", "the draw is after entries close")
    read_at = await comments_read_at(session, g.integration_account_id)
    if read_at is None or read_at < g.closes_at:
        raise ProblemError(
            409,
            "comments_not_read",
            "read the post's comments again first (Connected accounts, Sync): every comment "
            "made before entries closed must be in",
        )
    account = await session.get(IntegrationAccount, g.integration_account_id)
    rows = await session.scalars(
        select(CommunityComment)
        .where(
            CommunityComment.brand_id == g.brand_id,
            CommunityComment.integration_account_id == g.integration_account_id,
            CommunityComment.post_ref == g.post_ref,
        )
        .order_by(CommunityComment.commented_at, CommunityComment.platform_comment_id)
        .limit(MAX_ENTRIES * 4)
    )
    by_ref: dict[str, UUID] = {}
    comments = []
    for row in rows:
        by_ref[row.platform_comment_id] = row.id
        comments.append(
            draw.Comment(
                row.platform_comment_id,
                row.author_ref,
                row.author_name,
                row.text,
                row.commented_at,
                row.parent_ref,
            )
        )
    rules = draw.Rules(
        g.opens_at,
        g.closes_at,
        g.keyword,
        g.min_mentions,
        g.excluded,
        account.account_ref if account is not None else None,
    )
    chosen = draw.entries(comments, rules)[:MAX_ENTRIES]
    hashes = [draw.entry_hash(c.platform_comment_id) for c in chosen]
    for i, (c, h) in enumerate(zip(chosen, hashes, strict=True), start=1):
        session.add(
            GiveawayEntry(
                organization_id=g.organization_id,
                brand_id=g.brand_id,
                giveaway_id=g.id,
                position=i,
                comment_id=by_ref.get(c.platform_comment_id),
                platform_comment_id=c.platform_comment_id,
                entry_hash=h,
                author_ref=c.author_ref,
                author_name=c.author_name[:200],
                commented_at=c.commented_at,
            )
        )
    g.entries_hash = draw.entries_hash(hashes)
    g.status, g.drawn_at, g.drawn_by = "drawn", now, ctx.user_id
    await session.flush()
    for round_no in range(1, min(g.winners, len(chosen)) + 1):
        await _pick_next(session, g, round_no)
    await audit.record(
        session,
        ctx,
        "giveaways.drawn",
        "giveaway",
        g.id,
        {
            "entries": len(chosen),
            "entries_hash": g.entries_hash,
            "winners": min(g.winners, len(chosen)),
        },
    )
    return g


async def decide_pick(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    giveaway_id: UUID,
    pick_id: UUID,
    *,
    confirm: bool,
    reason: str | None,
) -> GiveawayPick | None:
    """Confirms a winner, or sets one aside (no answer in time, not eligible) with the
    reason, which draws the next one from the same secret. Returns the new pick, if any."""
    g = await session.scalar(
        select(Giveaway)
        .where(Giveaway.brand_id == brand_id, Giveaway.id == giveaway_id)
        .with_for_update()
    )
    if g is None:
        raise not_found("giveaway")
    pick = await session.scalar(
        select(GiveawayPick).where(GiveawayPick.giveaway_id == g.id, GiveawayPick.id == pick_id)
    )
    if pick is None:
        raise not_found("pick")
    if pick.status != "picked":
        raise ProblemError(409, "pick_decided", "this pick is decided already")
    now = datetime.now(UTC)
    pick.decided_by, pick.decided_at = ctx.user_id, now
    if confirm:
        pick.status = "confirmed"
        await session.flush()
        await audit.record(
            session,
            ctx,
            "giveaways.winner_confirmed",
            "giveaway_pick",
            pick.id,
            {"giveaway_id": str(g.id), "round": pick.round},
        )
        return None
    text = " ".join((reason or "").split())[:300]
    if not text:
        raise ProblemError(422, "validation_failed", "say why this winner is set aside")
    pick.status, pick.set_aside_reason = "set_aside", text
    await session.flush()
    last = max(p.round for p in await picks(session, g))
    nxt = await _pick_next(session, g, last + 1)
    await audit.record(
        session,
        ctx,
        "giveaways.winner_set_aside",
        "giveaway_pick",
        pick.id,
        {
            "giveaway_id": str(g.id),
            "round": pick.round,
            "reason": text,
            "next_round": nxt.round if nxt else None,
        },
    )
    return nxt
