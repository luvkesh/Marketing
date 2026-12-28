"""The asset library's uploads (backlog 4.3.1), on the knowledge documents' secure upload.

``start_upload`` creates an asset and its first version, or ``start_version`` a new version
of an asset, and issues a presigned POST limited to one key, one image type and a size.
The browser uploads straight to object storage. ``complete_upload`` confirms the object
exists; ``verify`` (run after the response) re-checks the size, detects the type from the
bytes, scans for malware, hashes, and decodes the image in a sandboxed child process for
its size and perceptual hash. Bytes the brand already keeps end the version as
``duplicate`` naming the version that has them; images that look almost the same as kept
ones are listed in ``similar_to`` for a person to see. A version that fails a check is
deleted from storage and records why. Every step is audited.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    Text,
    and_,
    cast,
    exists,
    func,
    not_,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.malware import ScanError, Scanner, ScanResult
from mos.core.storage import (
    ObjectStore,
    PresignedUpload,
    incoming_key,
    keep_checked,
    uploaded_key,
)
from mos.creative import audio_inspect, licences, video_inspect
from mos.creative import inspect as images
from mos.creative.models import AssetVersion, CreativeAsset
from mos.creative.video_maker_models import VideoCut, VideoProject
from mos.creative.video_models import OPEN_STATUSES as OPEN_JOBS
from mos.creative.video_models import VideoJob
from mos.knowledge.documents import UploadLimits

# Kinds a person can upload now; video arrives with the media provider (backlog 4.2.4) and
# templates with rendering (4.2.3).
UPLOADABLE: Final = ("image", "logo", "video")
MAX_SIMILAR: Final = 10


def storage_key(org_id: UUID, brand_id: UUID, asset_id: UUID, version_id: UUID) -> str:
    return f"org/{org_id}/brand/{brand_id}/assets/{asset_id}/{version_id}/original"


def actor(ctx: OrgContext) -> tuple[str, UUID | None]:
    return ctx.actor_type, ctx.actor_id


def clean_tags(tags: list[str]) -> list[str]:
    """Lower case, trimmed, each once, in the order given."""
    seen: list[str] = []
    for tag in tags:
        clean = " ".join(tag.split()).lower()
        if clean and clean not in seen:
            seen.append(clean)
    return seen


def _check_file(limits: UploadLimits, kind: str, content_type: str, size_bytes: int) -> None:
    if kind == "audio":
        # Only a person's own voice recording (Starring You) is uploaded as audio.
        if content_type != audio_inspect.WAV:
            raise ProblemError(
                415,
                "unsupported_type",
                "a voice recording is uploaded as a WAV file",
                {"allowed": [audio_inspect.WAV]},
            )
        allowed: tuple[str, ...] = (audio_inspect.WAV,)
    else:
        allowed = (video_inspect.MP4,) if kind == "video" else images.IMAGE_TYPES
    if content_type not in allowed:
        raise ProblemError(
            415,
            "unsupported_type",
            "a video is uploaded as an MP4"
            if kind == "video"
            else "only PNG, JPEG and WebP images can be uploaded",
            {"allowed": list(allowed)},
        )
    if size_bytes > limits.max_bytes:
        raise ProblemError(
            413, "file_too_large", "file exceeds the upload limit", {"max_bytes": limits.max_bytes}
        )


async def get_asset(session: AsyncSession, brand_id: UUID, asset_id: UUID) -> CreativeAsset:
    asset = await session.get(CreativeAsset, asset_id)
    if asset is None or asset.brand_id != brand_id:
        raise not_found("asset")
    return asset


async def get_version(session: AsyncSession, brand_id: UUID, version_id: UUID) -> AssetVersion:
    version = await session.get(AssetVersion, version_id)
    if version is None or version.brand_id != brand_id:
        raise not_found("asset version")
    return version


async def versions(session: AsyncSession, asset_id: UUID) -> list[AssetVersion]:
    """Newest first."""
    rows = await session.scalars(
        select(AssetVersion)
        .where(AssetVersion.asset_id == asset_id)
        .order_by(AssetVersion.version.desc())
    )
    return list(rows)


async def current_versions(
    session: AsyncSession, asset_ids: list[UUID]
) -> dict[UUID, AssetVersion]:
    """Each asset's newest stored version."""
    if not asset_ids:
        return {}
    rows = await session.scalars(
        select(AssetVersion)
        .where(AssetVersion.asset_id.in_(asset_ids), AssetVersion.status == "stored")
        .order_by(AssetVersion.asset_id, AssetVersion.version.desc())
        .ext(distinct_on(AssetVersion.asset_id))
    )
    return {v.asset_id: v for v in rows}


async def _filtered(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str,
    kind: str | None,
    q: str | None,
    tag: str | None,
    licence: licences.LicenceState | None,
) -> Select[CreativeAsset]:
    """The assets the filters keep. Empty assets (``_empty``) and the video maker's raw clips
    are never listed."""
    query = select(CreativeAsset).where(
        CreativeAsset.brand_id == brand_id,
        CreativeAsset.status == status,
        not_(_empty()),
        not_(_raw_clips()),
    )
    if kind is not None:
        query = query.where(CreativeAsset.kind == kind)
    if tag is not None:
        query = query.where(CreativeAsset.tags.contains([tag.strip().lower().lstrip("#")]))
    # The library shows tags as "#product": a search for "#product" finds the tag "product".
    words = " ".join((q or "").split()).lower().lstrip("#").strip()
    if words:
        pattern = "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(
            or_(
                func.lower(CreativeAsset.title).like(pattern, escape="\\"),
                CreativeAsset.tags.contains([words]),
            )
        )
    if licence is not None:
        query = licences.where_state(query, licence, await licences.today(session, brand_id))
    return query


async def list_assets(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str = "active",
    kind: str | None = None,
    q: str | None = None,
    tag: str | None = None,
    licence: licences.LicenceState | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[CreativeAsset]:
    """Newest first. ``q`` matches the title or a tag, in any case; ``licence`` keeps assets
    whose current licence is in that state today, in the brand's time zone. ``offset``
    skips that many, for the next page."""
    query = await _filtered(
        session, brand_id, status=status, kind=kind, q=q, tag=tag, licence=licence
    )
    rows = await session.scalars(
        query.order_by(CreativeAsset.created_at.desc(), CreativeAsset.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(rows)


def _empty() -> ColumnElement[bool]:
    """An asset with nothing in it and nothing on the way: every version was refused, was a
    copy or never came, and no video is being made or cut for it. It is a ghost of an upload
    or a cut that did not work, so no list shows it."""
    return and_(
        ~exists().where(
            AssetVersion.asset_id == CreativeAsset.id,
            AssetVersion.status.not_in(tuple(NOT_KEPT)),
        ),
        ~exists().where(VideoJob.asset_id == CreativeAsset.id, VideoJob.status.in_(OPEN_JOBS)),
        ~exists().where(VideoCut.asset_id == CreativeAsset.id, VideoCut.status.in_(OPEN_CUTS)),
    )


def _raw_clips() -> ColumnElement[bool]:
    """The video maker's raw clips, kept for cutting the sizes: part of a video, not a file
    of their own."""
    return exists().where(
        VideoProject.brand_id == CreativeAsset.brand_id,
        VideoProject.shots["_clips_asset"].astext == cast(CreativeAsset.id, Text),
    )


#: A video cut still being made.
OPEN_CUTS: Final = ("queued", "cutting")


async def has_content(session: AsyncSession, asset_id: UUID) -> bool:
    """Whether the asset has a kept version or one on the way (see ``_empty``)."""
    found = await session.scalar(
        select(CreativeAsset.id).where(CreativeAsset.id == asset_id, not_(_empty()))
    )
    return found is not None


async def count_assets(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str = "active",
    kind: str | None = None,
    q: str | None = None,
    tag: str | None = None,
    licence: licences.LicenceState | None = None,
) -> int:
    """How many assets :func:`list_assets` finds with the same filters, on every page."""
    query = await _filtered(
        session, brand_id, status=status, kind=kind, q=q, tag=tag, licence=licence
    )
    return int(await session.scalar(select(func.count()).select_from(query.subquery())) or 0)


async def _new_version(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    limits: UploadLimits,
    asset: CreativeAsset,
    number: int,
    *,
    filename: str,
    content_type: str,
    size_bytes: int,
) -> tuple[AssetVersion, PresignedUpload]:
    actor_type, actor_id = actor(ctx)
    version_id = uuid7()
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=asset.brand_id,
        asset_id=asset.id,
        version=number,
        origin="uploaded",
        status="awaiting_upload",
        filename=filename,
        declared_type=content_type,
        size_bytes=size_bytes,
        storage_key=storage_key(ctx.org_id, asset.brand_id, asset.id, version_id),
        similar_to=[],
        scan_status="pending",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    # The ticket writes to a staging key; ``verify`` copies the bytes it checked to the
    # version's own key, so a ticket used again cannot change a checked file.
    upload = await store.presign_upload(
        incoming_key(version.storage_key), content_type, limits.max_bytes, limits.url_ttl_seconds
    )
    await audit.record(
        session,
        ctx,
        "asset_version.upload_started",
        "asset_version",
        version.id,
        {
            "brand_id": str(asset.brand_id),
            "asset_id": str(asset.id),
            "version": number,
            "declared_type": content_type,
            "size_bytes": size_bytes,
        },
    )
    return version, upload


async def start_upload(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    limits: UploadLimits,
    brand_id: UUID,
    *,
    title: str,
    kind: str,
    tags: list[str],
    filename: str,
    content_type: str,
    size_bytes: int,
    recording: bool = False,
) -> tuple[CreativeAsset, AssetVersion, PresignedUpload]:
    """A new asset with its first version waiting for the upload. ``recording``: a
    person's own voice recording for Starring You, the one kind of audio uploaded (music
    comes from the licensed libraries)."""
    if recording and kind != "audio":
        raise ValueError("a recording is audio")
    if kind not in UPLOADABLE and not recording:
        raise ProblemError(
            422,
            "kind_not_uploadable",
            "only pictures, logos and videos can be uploaded",
            {"allowed": list(UPLOADABLE)},
        )
    _check_file(limits, kind, content_type, size_bytes)
    await _sweep_abandoned(session, ctx, store, limits, brand_id)
    actor_type, actor_id = actor(ctx)
    asset = CreativeAsset(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        kind=kind,
        title=" ".join(title.split()),
        tags=clean_tags(tags),
        status="active",
        data_realm="live",
        created_by_type=actor_type,
        created_by_id=actor_id,
    )
    session.add(asset)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "creative_asset.created",
        "creative_asset",
        asset.id,
        {"brand_id": str(brand_id), "kind": kind, "title": asset.title, "tags": asset.tags},
    )
    version, upload = await _new_version(
        session,
        ctx,
        store,
        limits,
        asset,
        1,
        filename=filename,
        content_type=content_type,
        size_bytes=size_bytes,
    )
    return asset, version, upload


#: Why a version that never got its file ended (the person's upload failed or stopped).
CANCELLED: Final = "upload_cancelled"


async def cancel_upload(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, brand_id: UUID, version_id: UUID
) -> AssetVersion:
    """The browser could not send the file (a dropped connection, storage refused it): the
    version waiting for it ends, and a new asset with nothing else in it is archived, so
    the library shows no empty card and a new try starts clean. Cancelling again is a no-op."""
    version = await get_version(session, brand_id, version_id)
    if version.status == "rejected" and version.status_reason == CANCELLED:
        return version
    if version.status != "awaiting_upload":
        raise ProblemError(409, "invalid_state", f"version is {version.status}")
    await _end_unsent(session, ctx, store, brand_id, version)
    return version


async def _end_unsent(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, brand_id: UUID, v: AssetVersion
) -> None:
    v.status, v.status_reason = "rejected", CANCELLED
    await session.flush()
    await audit.record(
        session,
        ctx,
        "asset_version.upload_cancelled",
        "asset_version",
        v.id,
        {"brand_id": str(brand_id), "asset_id": str(v.asset_id)},
    )
    await _archive_if_empty(session, ctx, brand_id, v)
    # Bytes that arrived after all are not kept: nothing checked them.
    await store.delete(incoming_key(v.storage_key))
    await store.delete(v.storage_key)


async def _sweep_abandoned(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, limits: UploadLimits, brand_id: UUID
) -> None:
    """Uploads the browser never finished (the tab was closed) whose upload address has long
    expired end as cancelled when the brand next uploads, so their empty cards go away."""
    cutoff = datetime.now(UTC) - timedelta(seconds=2 * limits.url_ttl_seconds)
    stale = await session.scalars(
        select(AssetVersion)
        .where(
            AssetVersion.brand_id == brand_id,
            AssetVersion.origin == "uploaded",
            AssetVersion.status == "awaiting_upload",
            AssetVersion.created_at < cutoff,
        )
        .limit(50)
        .with_for_update(skip_locked=True)
    )
    for v in list(stale):
        await _end_unsent(session, ctx, store, brand_id, v)


async def start_version(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    limits: UploadLimits,
    brand_id: UUID,
    asset_id: UUID,
    *,
    filename: str,
    content_type: str,
    size_bytes: int,
) -> tuple[AssetVersion, PresignedUpload]:
    """The asset's next version, waiting for the upload."""
    asset = await session.get(CreativeAsset, asset_id, with_for_update=True)
    if asset is None or asset.brand_id != brand_id:
        raise not_found("asset")
    _check_file(limits, asset.kind, content_type, size_bytes)
    if asset.status != "active":
        raise ProblemError(409, "asset_archived", "restore the asset before adding a version")
    if asset.kind not in UPLOADABLE:
        raise ProblemError(422, "kind_not_uploadable", "this asset's versions are not uploaded")
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == asset.id)
    )
    return await _new_version(
        session,
        ctx,
        store,
        limits,
        asset,
        (last or 0) + 1,
        filename=filename,
        content_type=content_type,
        size_bytes=size_bytes,
    )


async def complete_upload(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, brand_id: UUID, version_id: UUID
) -> AssetVersion:
    version = await get_version(session, brand_id, version_id)
    if version.status not in {"awaiting_upload", "failed"}:
        raise ProblemError(409, "invalid_state", f"version is {version.status}")
    if await uploaded_key(store, version.storage_key) is None:
        raise ProblemError(409, "upload_missing", "no uploaded file found for this version")
    version.status, version.status_reason = "verifying", None
    await session.flush()
    await audit.record(
        session, ctx, "asset_version.upload_completed", "asset_version", version.id, {}
    )
    return version


@dataclass(frozen=True)
class _Outcome:
    status: str
    reason: str | None = None
    detected_type: str | None = None
    sha256: str | None = None
    facts: images.ImageFacts | None = None
    scan: ScanResult | None = None
    video: video_inspect.VideoFacts | None = None
    audio: audio_inspect.AudioFacts | None = None


@dataclass(frozen=True)
class _Read:
    """Where the checked bytes were read from, and the bytes themselves."""

    source: str
    data: bytes = field(repr=False)


async def _check(
    store: ObjectStore, scanner: Scanner, limits: UploadLimits, version: AssetVersion
) -> tuple[_Outcome, _Read | None]:
    source = await uploaded_key(store, version.storage_key)
    info = None if source is None else await store.head(source)
    if source is None or info is None:
        return _Outcome("failed", "upload_missing"), None
    if info.size > limits.max_bytes:
        return _Outcome("rejected", "file_too_large"), None
    if info.size != version.size_bytes:
        return _Outcome("rejected", "size_mismatch"), None
    data = await store.read(source, limits.max_bytes)
    if len(data) != version.size_bytes:  # replaced between the size check and the read
        return _Outcome("rejected", "size_mismatch"), None
    return await _check_bytes(scanner, version, data), _Read(source, data)


async def _check_bytes(scanner: Scanner, version: AssetVersion, data: bytes) -> _Outcome:
    if version.declared_type == video_inspect.MP4:
        return await _check_video(scanner, data)
    if version.declared_type in audio_inspect.AUDIO_TYPES:
        return await _check_audio(scanner, version.declared_type, data)
    try:
        detected = images.resolve(version.declared_type, data)
    except images.InspectError as exc:
        return _Outcome("rejected", exc.code)
    try:
        scan = await scanner.scan(data)
    except ScanError:
        return _Outcome("failed", "scan_unavailable")
    if scan.verdict == "infected":
        return _Outcome("quarantined", "malware_detected", scan=scan)
    try:
        facts = await images.inspect(data, detected)
    except images.InspectError as exc:
        return _Outcome("rejected", exc.code, scan=scan)
    digest = hashlib.sha256(data).hexdigest()
    return _Outcome("stored", None, detected, digest, facts, scan)


async def _check_video(scanner: Scanner, data: bytes) -> _Outcome:
    """Generated and uploaded videos: MP4 from the bytes, malware scan,
    size and length from the file's boxes."""
    try:
        video_inspect.detect(data)
    except images.InspectError as exc:
        return _Outcome("rejected", "type_mismatch" if exc.code == "unsupported_type" else exc.code)
    try:
        scan = await scanner.scan(data)
    except ScanError:
        return _Outcome("failed", "scan_unavailable")
    if scan.verdict == "infected":
        return _Outcome("quarantined", "malware_detected", scan=scan)
    try:
        facts = video_inspect.inspect(data)
    except images.InspectError as exc:
        return _Outcome("rejected", exc.code, scan=scan)
    digest = hashlib.sha256(data).hexdigest()
    return _Outcome("stored", None, video_inspect.MP4, digest, scan=scan, video=facts)


async def _check_audio(scanner: Scanner, declared: str, data: bytes) -> _Outcome:
    """Sounds from free libraries: the type from the bytes (it must be the declared one),
    malware scan, and the length where the header gives it."""
    try:
        facts = audio_inspect.inspect(data)
    except images.InspectError as exc:
        return _Outcome("rejected", exc.code)
    if facts.mime != declared:
        return _Outcome("rejected", "type_mismatch")
    try:
        scan = await scanner.scan(data)
    except ScanError:
        return _Outcome("failed", "scan_unavailable")
    if scan.verdict == "infected":
        return _Outcome("quarantined", "malware_detected", scan=scan)
    digest = hashlib.sha256(data).hexdigest()
    return _Outcome("stored", None, facts.mime, digest, scan=scan, audio=facts)


async def _similar(
    session: AsyncSession, brand_id: UUID, version_id: UUID, phash: str
) -> list[str]:
    rows = await session.scalars(
        text(
            "SELECT id FROM asset_version WHERE brand_id = :brand AND status = 'stored' "
            "AND phash IS NOT NULL AND id <> :id AND bit_count(('x' || phash)::bit(64) "
            "# ('x' || :phash)::bit(64)) <= :bits ORDER BY created_at DESC LIMIT :limit"
        ),
        {
            "brand": brand_id,
            "id": version_id,
            "phash": phash,
            "bits": images.SIMILAR_BITS,
            "limit": MAX_SIMILAR,
        },
    )
    return [str(r) for r in rows]


async def verify(
    maker: async_sessionmaker[AsyncSession],
    ctx: OrgContext,
    store: ObjectStore,
    scanner: Scanner,
    limits: UploadLimits,
    brand_id: UUID,
    version_id: UUID,
) -> None:
    """Idempotent: does nothing unless the version is ``verifying``."""
    async with tenant_session(ctx, maker) as session:
        version = await get_version(session, brand_id, version_id)
        if version.status != "verifying":
            return
        key = version.storage_key
        session.expunge(version)

    outcome, read = await _check(store, scanner, limits, version)

    async with tenant_session(ctx, maker) as session:
        # One verification per brand at a time, so two uploads of the same bytes cannot
        # both be kept.
        await session.execute(
            text("SELECT id FROM brand WHERE id = :b FOR UPDATE"), {"b": brand_id}
        )
        version = await get_version(session, brand_id, version_id)
        if version.status != "verifying":
            return
        status, reason = outcome.status, outcome.reason
        if status == "stored" and outcome.sha256 is not None:
            kept = await session.scalar(
                select(AssetVersion.id).where(
                    AssetVersion.brand_id == brand_id,
                    AssetVersion.sha256 == outcome.sha256,
                    AssetVersion.status == "stored",
                )
            )
            if kept is not None:
                status, reason = "duplicate", None
                version.duplicate_of_id = kept
        if status == "stored" and read is not None and outcome.detected_type is not None:
            # What is served and used from now on is exactly what was checked.
            await keep_checked(store, read.source, key, read.data, outcome.detected_type)
        version.status, version.status_reason = status, reason
        if outcome.scan is not None:
            version.scan_status = outcome.scan.verdict
            version.scan_engine, version.scan_signature = (
                outcome.scan.engine,
                outcome.scan.signature,
            )
        if status == "stored" and outcome.facts is not None:
            version.detected_type, version.sha256 = outcome.detected_type, outcome.sha256
            version.width, version.height = outcome.facts.width, outcome.facts.height
            version.phash = outcome.facts.phash
            version.similar_to = await _similar(session, brand_id, version.id, outcome.facts.phash)
            version.verified_at = datetime.now(UTC)
        if status == "stored" and outcome.video is not None:
            version.detected_type, version.sha256 = outcome.detected_type, outcome.sha256
            version.width, version.height = outcome.video.width, outcome.video.height
            version.duration_ms = outcome.video.duration_ms
            version.verified_at = datetime.now(UTC)
        if status == "stored" and outcome.audio is not None:
            version.detected_type, version.sha256 = outcome.detected_type, outcome.sha256
            if outcome.audio.duration_ms is not None:
                version.duration_ms = outcome.audio.duration_ms
            version.verified_at = datetime.now(UTC)
        await session.flush()
        await audit.record(
            session,
            ctx,
            f"asset_version.{status}",
            "asset_version",
            version.id,
            {
                "brand_id": str(brand_id),
                "asset_id": str(version.asset_id),
                "reason": reason,
                "scan": version.scan_status,
                "duplicate_of": str(version.duplicate_of_id) if version.duplicate_of_id else None,
                "similar_to": version.similar_to,
            },
        )
        if status in NOT_KEPT:
            await _archive_if_empty(session, ctx, brand_id, version)
    if status in NOT_KEPT:
        await store.delete(key)
    if status in NOT_KEPT or status == "stored":
        # Checked (and copied, or refused): the upload ticket's object is not needed. A
        # check that could not run keeps it for the next try.
        await store.delete(incoming_key(key))


#: Version outcomes whose bytes are deleted: nothing of them stays to show or use.
NOT_KEPT: Final = frozenset({"rejected", "quarantined", "duplicate"})


async def _archive_if_empty(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, version: AssetVersion
) -> None:
    """A new asset whose only file was refused or was a copy has nothing in it: archive it,
    so the library does not list an empty card. An asset with another kept (or still
    arriving) version stays as it is."""
    other = await session.scalar(
        select(AssetVersion.id).where(
            AssetVersion.brand_id == brand_id,
            AssetVersion.asset_id == version.asset_id,
            AssetVersion.id != version.id,
            AssetVersion.status.in_(("stored", "awaiting_upload", "verifying")),
        )
    )
    if other is not None:
        return
    asset = await get_asset(session, brand_id, version.asset_id)
    if asset.status != "active":
        return
    asset.status = "archived"
    await session.flush()
    await audit.record(
        session,
        ctx,
        "creative_asset.archived",
        "creative_asset",
        asset.id,
        {"brand_id": str(brand_id), "reason": f"first_version_{version.status}"},
    )


async def set_status(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, asset_id: UUID, status: str
) -> CreativeAsset:
    """Archive an asset (it leaves the library's default view) or restore it."""
    asset = await get_asset(session, brand_id, asset_id)
    if status not in {"active", "archived"}:
        raise ProblemError(422, "validation_failed", "status is active or archived")
    if asset.status == status:
        return asset
    if status == "active" and not await has_content(session, asset.id):
        raise ProblemError(
            409,
            "asset_empty",
            "This file has no picture or video in it, so there is nothing to restore.",
        )
    asset.status = status
    await session.flush()
    action = "creative_asset.archived" if status == "archived" else "creative_asset.restored"
    await audit.record(
        session, ctx, action, "creative_asset", asset.id, {"brand_id": str(brand_id)}
    )
    return asset


async def download_url(
    session: AsyncSession, store: ObjectStore, brand_id: UUID, version_id: UUID, ttl_seconds: int
) -> str:
    version = await get_version(session, brand_id, version_id)
    if version.status != "stored" or version.detected_type is None:
        raise ProblemError(409, "not_downloadable", f"version is {version.status}")
    return await store.presign_download(
        version.storage_key, version.filename, version.detected_type, ttl_seconds
    )
