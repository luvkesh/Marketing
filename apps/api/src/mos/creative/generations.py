"""Generated images (backlog 4.2.4 part 2, 4.3.2): a person describes an image and the
media gateway makes it as a new version of an image asset.

The request is keyed by a hash of the provider, model, prompts, aspect ratio, seed and
format (``inputs_hash``). When the brand already keeps a generated version with that key
(stored, or still being checked), it is returned instead and nothing is generated or paid
for (``reused``). Otherwise the gateway makes the image within the organization's quotas
and the request's spend limit, every attempt in the ledger; the bytes are stored and the
version goes through the same checks as an upload (``assets.verify``: type, malware, hash,
size and perceptual hash). The version records how it was made (``generation``: provider,
model, prompts, settings, key, the gateway's generation id, price version) and its cost. An
asset without a current licence gets one with basis ``generated``, naming the provider and
its terms.

The same seed asks for the same image: give another seed for another take.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import assets, audio_inspect, licences
from mos.creative.models import AssetVersion, CreativeAsset
from mos.model_gateway import quota
from mos.model_gateway.media import (
    MAX_OBJECT_REFERENCES,
    MAX_REFERENCE_BYTES,
    REFERENCE_TYPES,
    ImageRequest,
    MediaGateway,
    MediaRoute,
    Reference,
    SpeechRequest,
)
from mos.model_gateway.media_choices import MediaChoice, MediaKind
from mos.model_gateway.types import Attribution

GENERATED_KINDS: Final = ("image", "video", "audio")
EXTENSIONS: Final = {"image/png": "png", "image/jpeg": "jpg"}
_REFUSALS: Final = {
    "rejected": (422, "generation_rejected", "the provider refused to make this image"),
    "unavailable": (503, "generation_unavailable", "no image provider could answer; try later"),
    "over_budget": (409, "over_budget", "the image costs more than the request's limit"),
}


def picked_choice(media: MediaGateway, key: str | None, kind: MediaKind) -> MediaChoice | None:
    """The model a person picked, checked: 422 ``model_unavailable`` when it is not one this
    workspace offers for ``kind``."""
    if key is None:
        return None
    found = next((c for c in media.choices() if c.key == key and c.kind == kind), None)
    if found is None:
        raise ProblemError(
            422, "model_unavailable", f"{key} is not a {kind} model this workspace offers"
        )
    return found


async def references_of(
    session: AsyncSession,
    store: ObjectStore,
    brand_id: UUID,
    version_ids: list[UUID],
    choice: MediaChoice | None,
) -> tuple[Reference, ...]:
    """The brand's stored pictures a new picture must show as they are (a product, a
    place): 404 for a version of another brand, 422 ``reference_unusable`` for one that is
    not a stored JPEG, PNG or WebP of at most 7 MB, and 422 ``model_takes_no_pictures``
    when the picked model draws from words only."""
    ids = list(dict.fromkeys(version_ids))
    if not ids:
        return ()
    if len(ids) > MAX_OBJECT_REFERENCES:
        raise ProblemError(
            422, "too_many_references", f"at most {MAX_OBJECT_REFERENCES} pictures to follow"
        )
    if choice is not None and not choice.takes_pictures:
        raise ProblemError(
            422,
            "model_takes_no_pictures",
            f"{choice.label} draws from words only: pick another model to use your pictures",
        )
    found: list[Reference] = []
    for vid in ids:
        version = await session.get(AssetVersion, vid)
        if version is None or version.brand_id != brand_id:
            raise not_found("asset version")
        if version.status == "duplicate" and version.duplicate_of_id is not None:
            version = await session.get(AssetVersion, version.duplicate_of_id) or version
        if (
            version.status != "stored"
            or version.detected_type not in REFERENCE_TYPES
            or version.size_bytes > MAX_REFERENCE_BYTES
        ):
            raise ProblemError(
                422,
                "reference_unusable",
                "a picture to follow is a stored JPEG, PNG or WebP of at most 7 MB",
                {"version_id": str(vid)},
            )
        data = await store.read(version.storage_key, MAX_REFERENCE_BYTES)
        found.append(Reference(data, version.detected_type, "object"))
    return tuple(found)


def inputs_hash(route: MediaRoute, request: ImageRequest) -> str:
    """The key of a generation request: the same key asks for the same image."""
    canonical = json.dumps(
        {
            "provider": route.provider,
            "model": route.model,
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt,
            "aspect_ratio": request.aspect_ratio,
            "seed": request.seed,
            "output_format": request.output_format,
            **(
                {"references": [[r.role, r.sha256] for r in request.references]}
                if request.references
                else {}
            ),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Generated:
    asset: CreativeAsset
    version: AssetVersion
    # True when an earlier version with the same key was returned and nothing was made.
    reused: bool
    cost_nanos: int
    currency: str


async def target(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    asset_id: UUID | None,
    title: str | None,
    tags: list[str],
    kind: str = "image",
) -> CreativeAsset:
    """The asset to add a generated version of ``kind`` to, or a new one named ``title``."""
    if asset_id is not None:
        asset = await session.get(CreativeAsset, asset_id, with_for_update=True)
        if asset is None or asset.brand_id != brand_id:
            raise not_found("asset")
        if asset.status != "active":
            raise ProblemError(409, "asset_archived", "restore the asset before adding a version")
        if asset.kind != kind:
            raise ProblemError(422, "kind_not_generated", f"this asset does not take {kind}s")
        return asset
    if title is None or not title.strip():
        raise ProblemError(422, "title_required", "name the new asset, or give an asset_id")
    actor_type, actor_id = assets.actor(ctx)
    asset = CreativeAsset(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        kind=kind,
        title=" ".join(title.split())[:200],
        tags=assets.clean_tags(tags),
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
    return asset


async def kept_version(
    session: AsyncSession, brand_id: UUID, keys: list[str]
) -> AssetVersion | None:
    """The brand's newest generated version with one of the keys, kept or being checked."""
    found: AssetVersion | None = await session.scalar(
        select(AssetVersion)
        .where(
            AssetVersion.brand_id == brand_id,
            AssetVersion.origin == "generated",
            AssetVersion.status.in_(("stored", "verifying")),
            AssetVersion.generation["inputs_hash"].astext.in_(keys),
        )
        .order_by(AssetVersion.created_at.desc())
        .limit(1)
    )
    return found


async def generate_image(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway | None,
    store: ObjectStore,
    brand_id: UUID,
    request: ImageRequest,
    *,
    asset_id: UUID | None = None,
    title: str | None = None,
    tags: list[str] | None = None,
    max_cost_nanos: int | None = None,
    attribution: Attribution | None = None,
    choice: str | None = None,
) -> Generated:
    """Makes the image as a new version of the asset (or of a new asset named ``title``),
    or returns the brand's version made from the same request. The new version is
    ``verifying``: run ``assets.verify`` after the transaction commits."""
    if media is None:
        raise ProblemError(
            503,
            "no_media_provider",
            "image generation is not turned on here (MOS_MEDIA_PROVIDER)",
        )
    picked = picked_choice(media, choice, "picture")
    keys = [inputs_hash(route, request) for route in media.chosen(list(media.routes), picked)]
    kept = await kept_version(session, brand_id, keys)
    if kept is not None:
        asset = await session.get(CreativeAsset, kept.asset_id)
        if asset is None:
            raise not_found("asset")
        await audit.record(
            session,
            ctx,
            "asset_version.generation_reused",
            "asset_version",
            kept.id,
            {"brand_id": str(brand_id), "inputs_hash": (kept.generation or {}).get("inputs_hash")},
        )
        return Generated(asset, kept, True, 0, media.currency)

    asset = await target(session, ctx, brand_id, asset_id, title, tags or [])
    try:
        made = await media.image(
            session,
            ctx,
            request,
            brand_id=brand_id,
            max_cost_nanos=max_cost_nanos,
            choice=picked,
            **({"attribution": attribution} if attribution is not None else {}),
        )
    except quota.QuotaExceededError as exc:
        raise ProblemError(
            429,
            "quota_exceeded",
            "the organization's model spend limit is reached",
            {"period": exc.status.period, "resets_at": exc.status.resets_at.isoformat()},
        ) from None
    if made.image is None or made.route is None:
        status, code, title_ = _REFUSALS[made.status]
        raise ProblemError(status, code, title_, {"generation_id": str(made.generation_id)})

    image, route = made.image, made.route
    if image.mime not in EXTENSIONS:
        raise ProblemError(502, "unexpected_media", f"the provider returned {image.mime}")
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == asset.id)
    )
    actor_type, actor_id = assets.actor(ctx)
    version_id = uuid7()
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        asset_id=asset.id,
        version=(last or 0) + 1,
        origin="generated",
        status="verifying",
        filename=f"generated-{version_id.hex[-8:]}.{EXTENSIONS[image.mime]}",
        declared_type=image.mime,
        size_bytes=len(image.content),
        storage_key=assets.storage_key(ctx.org_id, brand_id, asset.id, version_id),
        similar_to=[],
        generation={
            "provider": route.provider,
            "model": route.model,
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt,
            "aspect_ratio": request.aspect_ratio,
            "seed": request.seed,
            "output_format": request.output_format,
            # Pictures of people or things the model was shown, only when there were any.
            **(
                {"references": [[r.role, r.sha256] for r in request.references]}
                if request.references
                else {}
            ),
            "inputs_hash": inputs_hash(route, request),
            "generation_id": str(made.generation_id),
            "provider_request_id": image.provider_request_id,
            "price_version": media.price_version,
            "currency": media.currency,
        },
        cost_nanos=made.cost_nanos,
        scan_status="pending",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    await store.put_once(version.storage_key, image.content, image.mime)
    await audit.record(
        session,
        ctx,
        "asset_version.generated",
        "asset_version",
        version.id,
        {
            "brand_id": str(brand_id),
            "asset_id": str(asset.id),
            "version": version.version,
            "provider": route.provider,
            "model": route.model,
            "generation_id": str(made.generation_id),
            "cost_nanos": made.cost_nanos,
            "currency": media.currency,
        },
    )
    if asset.id not in await licences.current(session, [asset.id]):
        await licences.record(
            session,
            ctx,
            brand_id,
            asset.id,
            licences.Terms(
                basis="generated",
                licensor=f"{route.provider} ({route.model})",
                terms=media.terms(route),
            ),
        )
    return Generated(asset, version, False, made.cost_nanos, media.currency)


_SPEECH_REFUSALS: Final = {
    "rejected": (422, "speech_rejected", "the voice-over service refused to read a line"),
    "unavailable": (
        503,
        "speech_unavailable",
        "the voice-over service did not answer. Nothing was charged for the clips; make it "
        "again later, or remove the lines said aloud to make it without a voice",
    ),
    "over_budget": (409, "over_budget", "the voice-over costs more than the request's limit"),
}


def speech_hash(route: MediaRoute, request: SpeechRequest) -> str:
    """The key of a voice-over: the same route, voice, language, rate, pauses and words."""
    return hashlib.sha256(
        f"speech\n{route.provider}\n{route.model}\n{request.sha256}".encode()
    ).hexdigest()


async def generate_speech(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway,
    store: ObjectStore,
    brand_id: UUID,
    request: SpeechRequest,
    *,
    asset_id: UUID | None = None,
    title: str | None = None,
    tags: list[str] | None = None,
    max_cost_nanos: int | None = None,
    attribution: Attribution | None = None,
) -> Generated:
    """Reads the sentences aloud as a new ``verifying`` version of an audio asset (run
    ``assets.verify`` after commit), or returns the brand's version made from the same
    request, as ``generate_image`` does for pictures."""
    keys = [speech_hash(route, request) for route in media.speech_routes_for(request)]
    kept = await kept_version(session, brand_id, keys)
    if kept is not None:
        asset = await session.get(CreativeAsset, kept.asset_id)
        if asset is None:
            raise not_found("asset")
        return Generated(asset, kept, True, 0, media.currency)
    asset = await target(session, ctx, brand_id, asset_id, title, tags or [], kind="audio")
    try:
        made = await media.speak(
            session,
            ctx,
            request,
            brand_id=brand_id,
            max_cost_nanos=max_cost_nanos,
            **({"attribution": attribution} if attribution is not None else {}),
        )
    except quota.QuotaExceededError as exc:
        raise ProblemError(
            429,
            "quota_exceeded",
            "the organization's model spend limit is reached",
            {"period": exc.status.period, "resets_at": exc.status.resets_at.isoformat()},
        ) from None
    if made.speech is None or made.route is None:
        status, code, title_ = _SPEECH_REFUSALS[made.status]
        raise ProblemError(status, code, title_, {"generation_id": str(made.generation_id)})
    speech, route = made.speech, made.route
    if speech.mime not in audio_inspect.EXTENSIONS:
        raise ProblemError(502, "unexpected_media", f"the provider returned {speech.mime}")
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == asset.id)
    )
    actor_type, actor_id = assets.actor(ctx)
    version_id = uuid7()
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        asset_id=asset.id,
        version=(last or 0) + 1,
        origin="generated",
        status="verifying",
        filename=f"voice-{version_id.hex[-8:]}.{audio_inspect.EXTENSIONS[speech.mime]}",
        declared_type=speech.mime,
        size_bytes=len(speech.content),
        storage_key=assets.storage_key(ctx.org_id, brand_id, asset.id, version_id),
        similar_to=[],
        generation={
            "provider": route.provider,
            "model": route.model,
            "voice": request.voice,
            "language": request.language,
            "rate_percent": request.rate_percent,
            "pause_ms": request.pause_ms,
            "text": " ".join(request.sentences),
            "characters": request.characters,
            "inputs_hash": speech_hash(route, request),
            "generation_id": str(made.generation_id),
            "provider_request_id": speech.provider_request_id,
            "price_version": media.price_version,
            "currency": media.currency,
            "ai_made": True,
        },
        cost_nanos=made.cost_nanos,
        scan_status="pending",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    await store.put_once(version.storage_key, speech.content, speech.mime)
    await audit.record(
        session,
        ctx,
        "asset_version.generated",
        "asset_version",
        version.id,
        {
            "brand_id": str(brand_id),
            "asset_id": str(asset.id),
            "version": version.version,
            "provider": route.provider,
            "model": route.model,
            "voice": request.voice,
            "generation_id": str(made.generation_id),
            "cost_nanos": made.cost_nanos,
            "currency": media.currency,
        },
    )
    if asset.id not in await licences.current(session, [asset.id]):
        await licences.record(
            session,
            ctx,
            brand_id,
            asset.id,
            licences.Terms(
                basis="generated",
                licensor=f"{route.provider} ({route.model}, voice {request.voice})",
                terms=media.terms(route),
            ),
        )
    return Generated(asset, version, False, made.cost_nanos, media.currency)
