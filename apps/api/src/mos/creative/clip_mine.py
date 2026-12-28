"""Clip Mine (owner 2026-12-28): one long video (a talk, a podcast, a webinar) becomes about
ten short vertical clips, each with an opening line on screen and captions.

1. ``start_upload``: a person names the video, ticks that the business made it or may cut
   and post it (who, when and the words are kept; nothing is cut without it), says how
   many clips, how long and in which language, and gets an upload ticket for one MP4 of
   at most ``MAX_SOURCE_BYTES``. The browser sends the file straight to storage.
2. ``uploaded``: the file is there; the ``ClipMine`` workflow starts (outbox
   ``creative.clip_source_uploaded``).
3. ``check``: the file is read to disk in parts (never whole into memory), its MP4 boxes
   give its size and length (at most ``MAX_SOURCE_SECONDS``), and it is scanned for
   malware in overlapping parts. The source is never served to anyone: only clips cut
   from it, re-encoded here, are kept in the media library (and checked again there).
   The organization must have credits for the minutes and the clips before anything is
   paid for (``credits.require``).
4. ``listen``: Amazon Transcribe hears the words and their times
   (mos.model_gateway.transcription); they are kept on the source.
5. ``find``: the AI clip finder (``d4.clip_finder``) picks the moments when it has an
   active version; its picks are held to the rules in code (``clip_moments.check_picks``).
   Without it, or when none of its picks keep the rules, the rules picker chooses.
6. ``cut``: each moment is cut vertical with its opening line and captions
   (mos.creative.clip_cut) into a video asset of its own, then checked like any upload.
7. ``finish``: the credits are spent (minutes heard and clips made) and the source is
   ready. A person can change a clip's opening line, times or frame and cut it again.

Nothing here publishes: a clip is a video in the media library, posted through the
Studio, approvals and the publishing engine like any other.
"""

import hashlib
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import ClipFinderPicks, ClipFinderRequest, ClipFinderSentence
from mos.agents.registry import registry
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.malware import ScanError, Scanner
from mos.core.storage import ObjectStore, PresignedUpload
from mos.creative import assets, brand_card, clip_cut, generations, licences, video_inspect
from mos.creative import clip_moments as moments
from mos.creative.clip_mine_models import OPEN_SOURCE, ClipSource, MinedClip
from mos.creative.inspect import InspectError
from mos.creative.models import AssetVersion
from mos.model_gateway import transcription
from mos.model_gateway.transcription import Transcriber
from mos.outbox import service as outbox
from mos.plans import credits
from mos.tenancy.models import Brand

FINDER: Final = "d4.clip_finder"
UPLOADED: Final = "creative.clip_source_uploaded"
RIGHTS_TEXT: Final = (
    "Our business made this video, or has the right to cut it into clips and post them, "
    "and everyone who speaks or appears in it agreed to that."
)
# Amazon Transcribe takes files up to 2 GB; three hours keeps a run's cost in reach.
MAX_SOURCE_BYTES: Final = 2 * 1024**3
MAX_SOURCE_SECONDS: Final = 3 * 60 * 60
MIN_SOURCE_SECONDS: Final = 30
# The MP4 index (``moov``) is read into memory; a long video's index is a few megabytes.
MAX_INDEX_BYTES: Final = 64 * 1024 * 1024
# Malware scan in parts: what one clamd stream takes, overlapping so nothing at a seam is
# missed.
SCAN_PART: Final = 64 * 1024 * 1024
SCAN_OVERLAP: Final = 1024 * 1024
MAX_LIST: Final = 100
MAX_CLIP_BYTES: Final = 300 * 1024 * 1024
UPLOAD_TTL: Final = 3600
FIND_ACTION: Final = "clip_find_minute"
CUT_ACTION: Final = "clip_cut"
# Why a source or a clip did not finish, in words a person reads on the page.
FAILURES: Final[dict[str, str]] = {
    "not_uploaded": "The video never arrived. Upload it again.",
    "unsupported_type": "This is not an MP4 video. Export it as MP4 and upload it again.",
    "unreadable_video": "The video could not be read. Export it again as MP4 and retry.",
    "video_too_long": "The video is longer than three hours. Upload a shorter part.",
    "too_short": "The video is shorter than 30 seconds: there is nothing to cut from it.",
    "too_large": "The video is larger than 2 GB. Export it smaller and upload it again.",
    "infected": "The malware scan found something in this file, so it was not used.",
    "scan_unavailable": "The malware scan was not available. Try again in a few minutes.",
    "no_listener": "Hearing the words is not turned on here yet.",
    "listen_failed": "The words in the video could not be heard.",
    "no_words": "No speech was heard in the video, so there is nothing to cut by.",
    "no_moments": "No part of the video fits the clip length you asked for.",
    "credits_exhausted": "There are not enough credits for this video.",
    "timed_out": "It took too long. Try again.",
    "cut_failed": "The clip could not be cut.",
    "checks_failed": "The finished clip did not pass the file checks.",
    "clip_mine_failed": "Something went wrong. Try again.",
}


def say(kind: str | None) -> str | None:
    return FAILURES.get(kind or "", FAILURES["clip_mine_failed"]) if kind else None


def storage_key(org_id: UUID, brand_id: UUID, source_id: UUID) -> str:
    return f"org/{org_id}/brand/{brand_id}/clip-sources/{source_id}/source.mp4"


def finder_active() -> bool:
    return registry().get(FINDER) is not None


def _user(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person must say the video may be used")
    return ctx.actor_id


@dataclass(frozen=True)
class Started:
    source: ClipSource
    upload: PresignedUpload


async def start_upload(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    brand_id: UUID,
    *,
    title: str,
    filename: str,
    size_bytes: int,
    rights: bool,
    language: str = "auto",
    clip_length: str = "medium",
    clip_count: int = moments.DEFAULT_CLIPS,
    frame: str = "fill",
    captions: bool = True,
) -> Started:
    who = _user(ctx)
    if not rights:
        raise ProblemError(
            422, "rights_required", "tick that your business made this video or may use it"
        )
    if not title.strip():
        raise ProblemError(422, "title_required", "name the video")
    if not 0 < size_bytes <= MAX_SOURCE_BYTES:
        raise ProblemError(422, "too_large", FAILURES["too_large"])
    if not filename.lower().endswith((".mp4", ".m4v", ".mov")):
        raise ProblemError(422, "unsupported_type", FAILURES["unsupported_type"])
    if language != "auto" and language not in transcription.LANGUAGES:
        raise ProblemError(422, "validation_failed", "this language is not offered")
    if clip_length not in moments.LENGTHS:
        raise ProblemError(422, "validation_failed", "choose short, medium or long clips")
    if not 1 <= clip_count <= moments.MAX_CLIPS:
        raise ProblemError(422, "validation_failed", f"ask for 1 to {moments.MAX_CLIPS} clips")
    if frame not in ("fill", "fit"):
        raise ProblemError(422, "validation_failed", "choose fill or fit")
    source_id = uuid7()
    actor_type, actor_id = assets.actor(ctx)
    row = ClipSource(
        id=source_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        title=title.strip()[:200],
        status="uploading",
        filename=filename[:255],
        size_bytes=size_bytes,
        source_storage_key=storage_key(ctx.org_id, brand_id, source_id),
        rights_by=who,
        rights_at=datetime.now(UTC),
        rights_text=RIGHTS_TEXT,
        language=language,
        clip_length=clip_length,
        clip_count=clip_count,
        frame=frame,
        captions=captions,
        run_count=0,
        cost_nanos=0,
        created_by_type=actor_type,
        created_by_id=actor_id,
    )
    session.add(row)
    await session.flush()
    upload = await store.presign_upload(
        row.source_storage_key, video_inspect.MP4, size_bytes, UPLOAD_TTL
    )
    await audit.record(
        session,
        ctx,
        "clip_source.created",
        "clip_source",
        row.id,
        {
            "brand_id": str(brand_id),
            "size_bytes": size_bytes,
            "rights_text": RIGHTS_TEXT,
            "clip_count": clip_count,
            "clip_length": clip_length,
        },
    )
    return Started(row, upload)


async def get_source(session: AsyncSession, brand_id: UUID, source_id: UUID) -> ClipSource:
    row = await session.get(ClipSource, source_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("clip source")
    return row


async def list_sources(session: AsyncSession, brand_id: UUID) -> list[ClipSource]:
    return list(
        (
            await session.scalars(
                select(ClipSource)
                .where(ClipSource.brand_id == brand_id)
                .order_by(ClipSource.created_at.desc(), ClipSource.id.desc())
                .limit(MAX_LIST)
            )
        ).all()
    )


async def clips(session: AsyncSession, source_id: UUID) -> list[MinedClip]:
    return list(
        (
            await session.scalars(
                select(MinedClip)
                .where(MinedClip.source_id == source_id)
                .order_by(MinedClip.position, MinedClip.id)
            )
        ).all()
    )


async def _start_run(session: AsyncSession, ctx: OrgContext, row: ClipSource, step: str) -> None:
    row.run_count += 1
    row.error_kind = row.error_detail = None
    await session.flush()
    await outbox.emit(
        session, ctx, UPLOADED, "clip_source", row.id, {"run": row.run_count, "step": step},
        brand_id=row.brand_id,
    )  # fmt: skip


async def uploaded(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, brand_id: UUID, source_id: UUID
) -> ClipSource:
    """The browser says the file is sent: the checks and the rest start."""
    row = await session.get(ClipSource, source_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("clip source")
    if row.status != "uploading":
        return row
    found = await store.head(row.source_storage_key)
    if found is None:
        raise ProblemError(409, "not_uploaded", FAILURES["not_uploaded"])
    row.status = "checking"
    await _start_run(session, ctx, row, "check")
    await audit.record(
        session, ctx, "clip_source.uploaded", "clip_source", row.id,
        {"brand_id": str(brand_id), "size_bytes": found.size},
    )  # fmt: skip
    return row


async def again(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, source_id: UUID
) -> ClipSource:
    """Tries a failed source again from the first step it had not finished."""
    row = await session.get(ClipSource, source_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("clip source")
    if row.status != "failed":
        return row
    if row.error_kind in {"infected", "unsupported_type", "unreadable_video", "video_too_long",
                          "too_short", "too_large", "no_words", "not_uploaded"}:  # fmt: skip
        raise ProblemError(409, "cannot_retry", say(row.error_kind) or "")
    if row.words is None:
        step, row.status = ("listen", "listening") if row.duration_ms else ("check", "checking")
    elif await clips(session, row.id):
        step, row.status = "cut", "cutting"
        for c in await clips(session, row.id):
            if c.status == "failed":
                c.status, c.error_kind, c.error_detail = "queued", None, None
    else:
        step, row.status = "find", "finding"
    await _start_run(session, ctx, row, step)
    await audit.record(
        session, ctx, "clip_source.retried", "clip_source", row.id,
        {"brand_id": str(brand_id), "step": step},
    )  # fmt: skip
    return row


# --- the workflow's steps -------------------------------------------------------------------


async def locked(session: AsyncSession, source_id: UUID) -> ClipSource:
    row = await session.get(ClipSource, source_id, with_for_update=True)
    if row is None:
        raise not_found("clip source")
    return row


def _index_of(path: Path) -> bytes:
    """The file's ``ftyp`` and ``moov`` boxes only, read by seeking past everything else
    (the frames), for ``video_inspect``."""
    import struct

    kept: list[bytes] = []
    with path.open("rb") as f:
        size = path.stat().st_size
        at = 0
        boxes = 0
        while at + 8 <= size and boxes < video_inspect.MAX_BOXES:
            boxes += 1
            f.seek(at)
            head = f.read(16)
            length, kind = struct.unpack(">I4s", head[:8])
            header = 8
            if length == 1:
                if len(head) < 16:
                    raise InspectError("unreadable_video")
                length, header = struct.unpack(">Q", head[8:16])[0], 16
            elif length == 0:
                length = size - at
            if length < header or at + length > size:
                raise InspectError("unreadable_video")
            if kind in (b"ftyp", b"moov"):
                if length > MAX_INDEX_BYTES:
                    raise InspectError("unreadable_video")
                f.seek(at)
                kept.append(f.read(length))
            at += length
    data = b"".join(kept)
    if data[4:8] != b"ftyp":
        raise InspectError("unsupported_type")
    return data


async def _scan(scanner: Scanner, path: Path) -> tuple[str, str | None, str]:
    """(verdict, signature, engine) over the file in overlapping parts, and its SHA-256."""
    digest = hashlib.sha256()
    engine = "disabled"
    with path.open("rb") as f:
        tail = b""
        while True:
            part = f.read(SCAN_PART - len(tail))
            if not part:
                break
            digest.update(part)
            found = await scanner.scan(tail + part)
            engine = found.engine
            if found.verdict == "infected":
                return "infected", found.signature, engine
            tail = part[-SCAN_OVERLAP:]
    return ("clean" if engine != "disabled" else "not_scanned"), digest.hexdigest(), engine


async def check(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    scanner: Scanner,
    source_id: UUID,
) -> str:
    """Reads the file, checks it and asks whether the credits are there. Returns the
    source's status (``listening`` to go on)."""
    row = await locked(session, source_id)
    if row.status != "checking":
        return row.status
    key = row.source_storage_key
    with tempfile.TemporaryDirectory(prefix="mos-clipsrc-") as folder:
        path = Path(folder) / "source.mp4"
        if await store.head(key) is None:
            return await fail(session, ctx, row.id, "not_uploaded")
        written = await store.download_to(key, path, MAX_SOURCE_BYTES + 1)
        if written > MAX_SOURCE_BYTES:
            await store.delete(key)
            return await fail(session, ctx, row.id, "too_large")
        # Scanned before anything reads it as a video.
        try:
            verdict, signature_or_hash, engine = await _scan(scanner, path)
        except ScanError:
            return await fail(session, ctx, row.id, "scan_unavailable")
        if verdict == "infected":
            await store.delete(key)
            row.scan_status = "infected"
            await audit.record(
                session, ctx, "clip_source.infected", "clip_source", row.id,
                {"brand_id": str(row.brand_id), "signature": signature_or_hash, "engine": engine},
            )  # fmt: skip
            return await fail(session, ctx, row.id, "infected")
        try:
            facts = video_inspect.inspect(_index_of(path), MAX_SOURCE_SECONDS)
        except InspectError as exc:
            await store.delete(key)
            return await fail(session, ctx, row.id, str(exc) or "unreadable_video")
    if facts.duration_ms < MIN_SOURCE_SECONDS * 1000:
        return await fail(session, ctx, row.id, "too_short")
    row.size_bytes, row.sha256, row.scan_status = written, signature_or_hash, verdict
    row.width, row.height, row.duration_ms = facts.width, facts.height, facts.duration_ms
    try:
        await credits.require(session, ctx, FIND_ACTION, units=moments.minutes(facts.duration_ms))
        await credits.require(session, ctx, CUT_ACTION, units=row.clip_count)
    except ProblemError as problem:
        if problem.code != "credits_exhausted":
            raise
        return await fail(session, ctx, row.id, "credits_exhausted", problem.title)
    row.status = "listening"
    await session.flush()
    await audit.record(
        session, ctx, "clip_source.checked", "clip_source", row.id,
        {"brand_id": str(row.brand_id), "duration_ms": facts.duration_ms, "scan": verdict},
    )  # fmt: skip
    return row.status


def job_name(row: ClipSource) -> str:
    return f"mos-clip-{row.id.hex}-{row.run_count}"


async def listen(
    session: AsyncSession,
    ctx: OrgContext,
    listener: Transcriber | None,
    bucket: str,
    source_id: UUID,
) -> str:
    """Starts hearing the words (once per run)."""
    row = await locked(session, source_id)
    if row.status != "listening":
        return row.status
    if listener is None:
        return await fail(session, ctx, row.id, "no_listener")
    name = job_name(row)
    await listener.start(
        name, f"s3://{bucket}/{row.source_storage_key}", row.language,
        (row.duration_ms or 0) / 1000,
    )  # fmt: skip
    if row.transcript_job != name:
        row.transcript_job = name
        await session.flush()
        await audit.record(
            session, ctx, "clip_source.listening", "clip_source", row.id,
            {"brand_id": str(row.brand_id), "provider": listener.name, "job": name},
        )  # fmt: skip
    return "listening"


async def heard(
    session: AsyncSession, ctx: OrgContext, listener: Transcriber | None, source_id: UUID
) -> str:
    """``listening`` while the words are still being heard, then keeps them (``finding``)."""
    row = await locked(session, source_id)
    if row.status != "listening":
        return row.status
    if listener is None or row.transcript_job is None:
        return await fail(session, ctx, row.id, "no_listener")
    state = await listener.state(row.transcript_job)
    if state.state == "running":
        return "listening"
    if state.state == "failed":
        return await fail(session, ctx, row.id, "listen_failed", state.reason)
    words = moments.words_from_transcribe(state.document)
    await listener.discard(row.transcript_job)
    if not words:
        return await fail(session, ctx, row.id, "no_words")
    row.words = moments.compact(words)
    row.heard_language = (state.language or row.language)[:10]
    row.cost_nanos += transcription.cost_nanos((row.duration_ms or 0) / 1000)
    row.status = "finding"
    await session.flush()
    await audit.record(
        session, ctx, "clip_source.heard", "clip_source", row.id,
        {"brand_id": str(row.brand_id), "words": len(words), "language": row.heard_language},
    )  # fmt: skip
    return row.status


def sentences_of(row: ClipSource) -> list[moments.Sentence]:
    return moments.sentences(moments.expand(row.words))


async def finder_input(session: AsyncSession, row: ClipSource) -> ClipFinderRequest:
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    card = await brand_card.load(session, row.brand_id)
    low, high = moments.LENGTHS[row.clip_length]
    return ClipFinderRequest(
        brand_name=brand.name[:200],
        business_summary=(card.text or "")[:1_000] or None,
        title=row.title,
        language=row.heard_language or ("en-IN" if row.language == "auto" else row.language),
        clips_wanted=row.clip_count,
        min_seconds=low,
        max_seconds=high,
        max_hook_words=moments.MAX_HOOK_WORDS,
        sentences=[
            ClipFinderSentence(i=s.index, start=round(s.start, 2), end=round(s.end, 2),
                               text=s.text[:600])
            for s in sentences_of(row)[:3_000]
        ],
    )  # fmt: skip


async def record_moments(
    session: AsyncSession,
    ctx: OrgContext,
    source_id: UUID,
    picks: ClipFinderPicks | None,
    execution_id: UUID | None = None,
) -> str:
    """Keeps the moments: the AI's picks that keep the rules, else the rules picker's. The
    clips are queued to be cut (``cutting``)."""
    row = await locked(session, source_id)
    if row.status != "finding":
        return row.status
    found = sentences_of(row)
    chosen: list[moments.Moment] = []
    dropped: list[moments.Dropped] = []
    picked_by = "rules"
    if picks is not None:
        chosen, dropped = moments.check_picks(
            found,
            row.clip_length,
            row.clip_count,
            [
                moments.Pick(p.first_sentence, p.last_sentence, p.hook, p.title, p.why, p.score)
                for p in picks.clips
            ],
        )
        picked_by = "ai" if chosen else "rules"
    if not chosen:
        chosen = moments.rules_pick(found, row.clip_length, row.clip_count)
    if not chosen:
        return await fail(session, ctx, row.id, "no_moments")
    chosen.sort(key=lambda m: -m.score)
    for n, moment in enumerate(chosen, start=1):
        session.add(
            MinedClip(
                id=uuid7(),
                organization_id=row.organization_id,
                brand_id=row.brand_id,
                source_id=row.id,
                position=n,
                status="queued",
                start_ms=round(moment.start * 1000),
                end_ms=round(moment.end * 1000),
                hook=moment.hook[:120],
                title=moment.title[:200],
                why=moment.why[:400],
                score=moment.score,
                focus=50,
                cut_count=0,
            )
        )
    row.picked_by = picked_by
    row.status = "cutting"
    await session.flush()
    await audit.record(
        session, ctx, "clip_source.moments_found", "clip_source", row.id,
        {
            "brand_id": str(row.brand_id), "picked_by": picked_by, "clips": len(chosen),
            "dropped": [f"{d.index}:{d.reason}" for d in dropped],
            "execution_id": str(execution_id) if execution_id else None,
        },
    )  # fmt: skip
    return row.status


async def to_cut(session: AsyncSession, source_id: UUID) -> list[UUID]:
    """The clips waiting to be cut, in order."""
    return [c.id for c in await clips(session, source_id) if c.status in ("queued", "cutting")]


@dataclass(frozen=True)
class CutMade:
    version_id: UUID | None
    status: str


async def cut_clip(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, clip_id: UUID
) -> CutMade:
    """Cuts one clip into a ``verifying`` version of its video asset (run ``assets.verify``
    after commit). A retry after the version was kept finds it."""
    clip = await session.get(MinedClip, clip_id, with_for_update=True)
    if clip is None:
        raise not_found("clip")
    row = await locked(session, clip.source_id)
    if clip.status not in ("queued", "cutting"):
        return CutMade(clip.asset_version_id, clip.status)
    if clip.asset_id is None:
        asset = await generations.target(
            session, ctx, row.brand_id, None, f"{row.title}: {clip.title}"[:200],
            ["clip-mine"], kind="video",
        )  # fmt: skip
        clip.asset_id = asset.id
        await session.flush()
    run = clip.cut_count + 1
    made = await session.scalar(
        select(AssetVersion).where(
            AssetVersion.asset_id == clip.asset_id,
            AssetVersion.generation["clip_cut"].as_integer() == run,
        )
    )
    if made is not None:
        return CutMade(made.id, "cutting")
    start, end = clip.start_ms / 1000, clip.end_ms / 1000
    words = moments.words_between(moments.expand(row.words), start, end)
    with tempfile.TemporaryDirectory(prefix="mos-clipcut-") as folder:
        path = Path(folder) / "source.mp4"
        await store.download_to(row.source_storage_key, path, MAX_SOURCE_BYTES)
        try:
            cut = await clip_cut.cut(
                path,
                start=start,
                end=end,
                frame=clip.frame or row.frame,
                focus=clip.focus / 100,
                hook=clip.hook,
                captions=moments.captions(words, start) if row.captions else None,
            )
        except clip_cut.ClipCutError as exc:
            clip.status, clip.error_kind = "failed", exc.code[:40]
            clip.error_detail = exc.detail or None
            await session.flush()
            return CutMade(None, "failed")
    if len(cut.content) > MAX_CLIP_BYTES:
        clip.status, clip.error_kind = "failed", "cut_failed"
        await session.flush()
        return CutMade(None, "failed")
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == clip.asset_id)
    )
    actor_type, actor_id = assets.actor(ctx)
    version_id = uuid7()
    version = AssetVersion(
        id=version_id,
        organization_id=row.organization_id,
        brand_id=row.brand_id,
        asset_id=clip.asset_id,
        version=(last or 0) + 1,
        origin="rendered",
        status="verifying",
        filename=f"clip-{clip.position}-{version_id.hex[-8:]}.mp4",
        declared_type=video_inspect.MP4,
        size_bytes=len(cut.content),
        storage_key=assets.storage_key(row.organization_id, row.brand_id, clip.asset_id,
                                       version_id),
        similar_to=[],
        generation={
            "renderer": "clip_mine@1",
            "clip_source_id": str(row.id),
            "mined_clip_id": str(clip.id),
            "clip_cut": run,
            "start_ms": clip.start_ms,
            "end_ms": clip.end_ms,
            "hook": clip.hook,
            "frame": clip.frame or row.frame,
            "focus": clip.focus,
            "captions": row.captions,
            "width": cut.width,
            "height": cut.height,
            "duration_ms": cut.duration_ms,
            "ai_made": False,
        },
        cost_nanos=0,
        scan_status="pending",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=datetime.now(UTC),
    )  # fmt: skip
    session.add(version)
    clip.status = "cutting"
    await session.flush()
    await store.put_once(version.storage_key, cut.content, video_inspect.MP4)
    await audit.record(
        session, ctx, "asset_version.rendered", "asset_version", version.id,
        {"brand_id": str(row.brand_id), "asset_id": str(clip.asset_id),
         "clip_source_id": str(row.id), "mined_clip_id": str(clip.id)},
    )  # fmt: skip
    if clip.asset_id not in await licences.current(session, [clip.asset_id]):
        await licences.record(
            session,
            ctx,
            row.brand_id,
            clip.asset_id,
            licences.Terms(
                basis="owned",
                terms=(
                    f"Cut from the business's own video \u201c{row.title}\u201d, which a "
                    f"person said on {row.rights_at:%Y-%m-%d} the business made or may use: "
                    f"{row.rights_text}"
                ),
            ),
        )
    return CutMade(version.id, "cutting")


async def clip_kept(session: AsyncSession, ctx: OrgContext, clip_id: UUID, version_id: UUID) -> str:
    """After the clip's file checks: ready, or failed with the checks' reason."""
    clip = await session.get(MinedClip, clip_id, with_for_update=True)
    if clip is None:
        raise not_found("clip")
    if clip.status in ("ready", "failed", "dropped"):
        return clip.status
    version = await session.get(AssetVersion, version_id)
    if version is not None and version.status == "duplicate" and version.duplicate_of_id:
        version = await session.get(AssetVersion, version.duplicate_of_id)
    if version is None or version.status != "stored":
        clip.status, clip.error_kind = "failed", "checks_failed"
        clip.error_detail = version.status_reason if version else None
    else:
        clip.status, clip.asset_version_id = "ready", version.id
        clip.cut_count += 1
    await session.flush()
    return clip.status


async def finish(session: AsyncSession, ctx: OrgContext, source_id: UUID) -> str:
    """Pays for the run (the minutes heard once, and each clip made) and ends it: ready
    when at least one clip is, else failed."""
    row = await locked(session, source_id)
    if row.status != "cutting":
        return row.status
    every = await clips(session, row.id)
    for c in every:  # a clip the run did not reach is not left waiting
        if c.status in ("queued", "cutting"):
            c.status, c.error_kind = "failed", "not_made"
    ready = [c for c in every if c.status == "ready"]
    if not ready:
        first = next((c for c in every if c.status == "failed"), None)
        return await fail(session, ctx, row.id, "cut_failed", first.error_kind if first else None)
    await credits.spend(
        session, ctx, FIND_ACTION, key=f"clip_source:{row.id}:find",
        by="clip_mine", units=moments.minutes(row.duration_ms or 0),
    )  # fmt: skip
    for c in ready:
        await credits.spend(
            session, ctx, CUT_ACTION, key=f"mined_clip:{c.id}:{c.cut_count}", by="clip_mine"
        )
    row.status, row.finished_at = "ready", datetime.now(UTC)
    await session.flush()
    await audit.record(
        session, ctx, "clip_source.ready", "clip_source", row.id,
        {"brand_id": str(row.brand_id), "clips": len(ready), "picked_by": row.picked_by,
         "cost_nanos": row.cost_nanos},
    )  # fmt: skip
    return row.status


async def fail(
    session: AsyncSession,
    ctx: OrgContext,
    source_id: UUID,
    kind: str,
    detail: str | None = None,
) -> str:
    row = await locked(session, source_id)
    if row.status not in (*OPEN_SOURCE, "uploading"):
        return row.status
    row.status, row.error_kind = "failed", kind[:40]
    row.error_detail = (detail or "")[:600] or None
    for c in await clips(session, row.id):
        if c.status in ("queued", "cutting"):
            c.status, c.error_kind = "failed", "not_made"
    await session.flush()
    await audit.record(
        session, ctx, "clip_source.failed", "clip_source", row.id,
        {"brand_id": str(row.brand_id), "reason": row.error_kind, "detail": row.error_detail},
    )  # fmt: skip
    return row.status


# --- a person's changes to one clip -----------------------------------------------------------


async def change_clip(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    clip_id: UUID,
    *,
    hook: str | None = None,
    title: str | None = None,
    start_ms: int | None = None,
    end_ms: int | None = None,
    focus: int | None = None,
    frame: str | None = None,
    drop: bool | None = None,
) -> MinedClip:
    """Changes a clip's words, times or frame; a ready clip is cut again (one more clip's
    credits once it is made). Dropping takes it out of the list (its file stays)."""
    clip = await session.get(MinedClip, clip_id, with_for_update=True)
    if clip is None or clip.brand_id != brand_id:
        raise not_found("clip")
    row = await locked(session, clip.source_id)
    if row.status in OPEN_SOURCE:
        raise ProblemError(409, "being_made", "wait until the clips are made")
    changed: dict[str, object] = {}
    if drop is not None:
        clip.status = "dropped" if drop else ("ready" if clip.asset_version_id else "failed")
        if clip.status == "failed":
            clip.error_kind = clip.error_kind or "not_made"
        changed["dropped"] = drop
    if hook is not None:
        hook = " ".join(hook.split())
        problem = moments.hook_problem(hook)
        if problem is not None:
            raise ProblemError(422, problem, "keep the opening line to about nine words")
        clip.hook, changed["hook"] = hook, hook
    if title is not None and title.strip():
        clip.title, changed["title"] = " ".join(title.split())[:200], True
    if start_ms is not None or end_ms is not None:
        start = clip.start_ms if start_ms is None else start_ms
        end = clip.end_ms if end_ms is None else end_ms
        limit = row.duration_ms or 0
        low, high = moments.LENGTHS["short"][0], moments.LENGTHS["long"][1]
        if not (0 <= start < end <= limit and low * 1000 <= end - start <= high * 1000):
            raise ProblemError(
                422, "validation_failed", f"a clip lasts {low:g} to {high:g} seconds"
            )
        clip.start_ms, clip.end_ms = start, end
        changed["times"] = [start, end]
    if focus is not None:
        if not 0 <= focus <= 100:
            raise ProblemError(422, "validation_failed", "focus is 0 to 100")
        clip.focus, changed["focus"] = focus, focus
    if frame is not None:
        if frame not in ("fill", "fit"):
            raise ProblemError(422, "validation_failed", "choose fill or fit")
        clip.frame, changed["frame"] = frame, frame
    recut = bool({"hook", "times", "focus", "frame"} & changed.keys()) and clip.status != "dropped"
    if recut:
        await credits.require(session, ctx, CUT_ACTION)
        clip.status, clip.asset_version_id = "queued", None
        clip.error_kind = clip.error_detail = None
        row.status = "cutting"
        await _start_run(session, ctx, row, "cut")
    await session.flush()
    await audit.record(
        session, ctx, "mined_clip.changed", "mined_clip", clip.id,
        {"brand_id": str(brand_id), "changed": changed, "recut": recut},
    )  # fmt: skip
    return clip
