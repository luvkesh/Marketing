"""Studio pictures from the owner's own photo (backlog S.2, "Snap a photo, get a post").

A person picks one of the brand's stored photos and a look. The product is cut out of the
photo once (``cutout``: the media gateway removes the background; the cut-out is kept as
its own image asset, so every later look of the same photo starts from it at no cost), and
``picture`` places it on a new background:

- a plain look draws a soft backdrop and shadow in our own code, at no model cost;
- a scene look asks the media gateway to paint a background around the product from the
  look's prompt (inpainting everything but the product), then puts the photo's own product
  over the result again. The product's pixels are never the model's: the picture shows
  what is sold, and only its surroundings are generated.

Each picture is a new image asset whose version goes through the upload checks
(``assets.verify``), records how it was made (``generation``: the look, the source photo,
the cut-out, the provider and model, its key and cost) and carries a ``generated`` licence
that names the provider and the photo it was made from, within the photo's own licence
dates. A photo without a licence that is valid today is refused: say whose photo it is
first.

Requests are keyed like generated images (``inputs_hash`` of the photo's bytes, the look,
the size, the colours, the seed and the route): the same request returns the picture
already made and costs nothing. Call ``cutout`` and ``picture`` in separate transactions,
so a cut-out that was paid for is kept when the picture then fails.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Final, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import assets, generations, licences, photo_stage
from mos.creative.inspect import IMAGE_TYPES
from mos.creative.models import AssetVersion, CreativeAsset
from mos.model_gateway import quota
from mos.model_gateway.media import (
    MAX_SEED,
    VIDEO_RESOLUTIONS,
    EditRequest,
    ImageGeneration,
    MediaGateway,
    MediaRoute,
    SourceImage,
    VideoRequest,
)

# The short video offered from a picture (backlog S.5): upright, the shortest clip.
VIDEO_SECONDS: Final = 5
VIDEO_RESOLUTION: Final = "720p"
VIDEO_SHAPE: Final = "9:16"
RENDERER: Final = "photoshoot@1"
CUTOUT_TAG: Final = "cut-out"
PICTURE_TAG: Final = "studio-picture"
USABLE_LICENCES: Final = ("valid", "expiring")
# Width and height per shape, about one megapixel: what the common image models make,
# and large enough to start a video from.
SIZES: Final[dict[str, tuple[int, int]]] = {
    "1:1": (1024, 1024),
    "4:5": (896, 1120),
    "9:16": (768, 1344),
}
Shape = Literal["1:1", "4:5", "9:16"]
_COLOUR: Final = re.compile(r"^#[0-9a-f]{6}$")
_AVOID: Final = (
    "text, letters, watermark, logo, people, hands, extra objects, clutter, "
    "blurry, distorted, low quality"
)


@dataclass(frozen=True)
class Look:
    """A background for the product. ``plain`` looks are drawn here from two colours
    (``colour`` looks take the request's colour); ``scene`` looks are painted by the model
    from ``prompt``."""

    key: str
    label: str
    kind: Literal["plain", "scene"]
    top: str | None = None
    bottom: str | None = None
    prompt: str | None = None


_SCENE: Final = (
    "Professional product photograph. {place} Soft natural light, gentle realistic shadow "
    "under the product, shallow depth of field, clean uncluttered composition, "
    "photorealistic, high detail."
)
LOOKS: Final[dict[str, Look]] = {
    look.key: look
    for look in (
        Look("white", "Clean white", "plain", top="#ffffff", bottom="#ececec"),
        Look("soft_grey", "Soft grey", "plain", top="#f3f4f6", bottom="#d5d8dd"),
        Look("warm", "Warm cream", "plain", top="#fbf3e4", bottom="#ecd9b8"),
        Look("colour", "Your colour", "plain"),
        Look(
            "marble",
            "Marble counter",
            "scene",
            prompt=_SCENE.format(
                place="The product stands on a white marble counter in front of a softly "
                "blurred bright kitchen."
            ),
        ),
        Look(
            "wood",
            "Wooden table",
            "scene",
            prompt=_SCENE.format(
                place="The product stands on a warm wooden table in front of a softly "
                "blurred cosy room."
            ),
        ),
        Look(
            "outdoors",
            "Outdoors",
            "scene",
            prompt=_SCENE.format(
                place="The product stands on a stone ledge outdoors in front of softly "
                "blurred green leaves in morning sunlight."
            ),
        ),
        Look(
            "festive",
            "Festive lights",
            "scene",
            prompt=_SCENE.format(
                place="The product stands on a polished surface in front of softly blurred "
                "warm golden festive lights."
            ),
        ),
        Look(
            "pastel",
            "Pastel studio",
            "scene",
            prompt=_SCENE.format(
                place="The product stands on a round pastel podium in a minimal pastel "
                "studio with a smooth curved wall."
            ),
        ),
    )
}


@dataclass(frozen=True)
class Cutout:
    version: AssetVersion
    # True when the photo's cut-out was already kept and nothing was made.
    reused: bool
    cost_nanos: int


@dataclass(frozen=True)
class Made:
    asset: CreativeAsset
    version: AssetVersion
    reused: bool
    cost_nanos: int
    currency: str


def _gateway(media: MediaGateway | None, look: Look | None = None) -> MediaGateway:
    if media is None or not media.edit_routes("remove_background"):
        raise ProblemError(
            503, "no_photo_editing", "studio pictures are not turned on here (MOS_MEDIA_PROVIDER)"
        )
    if look is not None and look.kind == "scene" and not media.edit_routes("inpaint"):
        raise ProblemError(503, "no_photo_editing", "painted backgrounds are not turned on here")
    return media


def _key(kind: str, facts: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"renderer": RENDERER, "kind": kind, **facts}, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _routes(routes: tuple[MediaRoute, ...]) -> list[dict[str, str]]:
    return [{"provider": r.provider, "model": r.model} for r in routes]


async def _source(
    session: AsyncSession, brand_id: UUID, version_id: UUID, today: date
) -> tuple[AssetVersion, CreativeAsset, licences.Shown]:
    """The photo, its asset and its licence state; refused unless it is a stored image of
    the brand's, of an active image asset, with a licence valid today."""
    version = await session.get(AssetVersion, version_id)
    if version is None or version.brand_id != brand_id:
        raise not_found("asset version")
    asset = await session.get(CreativeAsset, version.asset_id)
    if (
        asset is None
        or asset.status != "active"
        or asset.kind != "image"
        or version.status != "stored"
        or version.detected_type not in IMAGE_TYPES
        or version.sha256 is None
    ):
        raise ProblemError(
            422, "photo_unusable", "the photo is a stored image of an active image asset"
        )
    if CUTOUT_TAG in asset.tags or PICTURE_TAG in asset.tags:
        raise ProblemError(
            422, "photo_unusable", "start from the photo itself, not from a picture made of it"
        )
    (shown,) = await licences.shown(session, brand_id, [version.id], today)
    if shown.state not in USABLE_LICENCES:
        raise ProblemError(
            422,
            "photo_unlicensed",
            f"say whose photo this is first: its licence is {shown.state.replace('_', ' ')} today",
            {"licence_state": shown.state},
        )
    return version, asset, shown


def _refuse(made: ImageGeneration) -> ProblemError:
    status, code, title = generations._REFUSALS[made.status]
    return ProblemError(status, code, title, {"generation_id": str(made.generation_id)})


def _quota(exc: quota.QuotaExceededError) -> ProblemError:
    return ProblemError(
        429,
        "quota_exceeded",
        "the organization's model spend limit is reached",
        {"period": exc.status.period, "resets_at": exc.status.resets_at.isoformat()},
    )


def _stage(exc: photo_stage.StageError) -> ProblemError:
    titles = {
        "no_subject": "no product could be found in the photo; try a photo where it stands out",
        "photo_too_small": "the photo is too small",
        "photo_too_narrow": "the photo is too long and narrow",
        "image_too_large": "the photo is too large",
    }
    code = exc.code if exc.code in titles else "unreadable_image"
    return ProblemError(422, code, titles.get(code, "the picture could not be read"))


async def _keep(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    asset: CreativeAsset,
    content: bytes,
    generation: dict[str, Any],
    cost_nanos: int,
    name: str,
    mime: str = "image/png",
) -> AssetVersion:
    """The image as the asset's next version, ``verifying``."""
    ending = "jpg" if mime == "image/jpeg" else "png"
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == asset.id)
    )
    actor_type, actor_id = assets.actor(ctx)
    version_id = uuid7()
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=asset.brand_id,
        asset_id=asset.id,
        version=(last or 0) + 1,
        origin="generated",
        status="verifying",
        filename=f"{name}-{version_id.hex[-8:]}.{ending}",
        declared_type=mime,
        size_bytes=len(content),
        storage_key=assets.storage_key(ctx.org_id, asset.brand_id, asset.id, version_id),
        similar_to=[],
        generation=generation,
        cost_nanos=cost_nanos,
        scan_status="pending",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    await store.put_once(version.storage_key, content, mime)
    return version


def _terms(media: MediaGateway, route: MediaRoute) -> str:
    try:
        return media.terms(route)
    except KeyError:  # the cut-out was made by a provider this process no longer has
        return f"Made with {route.provider} ({route.model})."


async def _license(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway,
    route: MediaRoute,
    asset: CreativeAsset,
    photo: CreativeAsset,
    shown: licences.Shown,
) -> None:
    await licences.record(
        session,
        ctx,
        asset.brand_id,
        asset.id,
        licences.Terms(
            basis="generated",
            licensor=f"{route.provider} ({route.model})",
            terms=(
                f"{_terms(media, route)} Made from the brand's photo {photo.title!r}; "
                "that photo's licence applies too."
            ),
            starts_on=shown.starts_on,
            expires_on=shown.expires_on,
        ),
    )


async def cutout(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway | None,
    store: ObjectStore,
    brand_id: UUID,
    source_version_id: UUID,
    *,
    max_bytes: int,
    max_cost_nanos: int | None = None,
) -> Cutout:
    """The photo's product without its background, kept as a version of its own asset, or
    the one already kept. A new version is ``verifying``: run ``assets.verify`` after the
    transaction commits."""
    gateway = _gateway(media)
    today = await licences.today(session, brand_id)
    photo, photo_asset, shown = await _source(session, brand_id, source_version_id, today)
    routes = gateway.edit_routes("remove_background")
    keys = [_key("cutout", {"photo": photo.sha256, "route": r}) for r in _routes(routes)]
    kept = await generations.kept_version(session, brand_id, keys)
    if kept is not None:
        return Cutout(kept, True, 0)

    try:
        prepared = await photo_stage.prepare(await store.read(photo.storage_key, max_bytes))
    except photo_stage.StageError as exc:
        raise _stage(exc) from None
    request = EditRequest(
        "remove_background",
        SourceImage(prepared.content, prepared.mime, prepared.width, prepared.height),
    )
    try:
        made = await gateway.edit(
            session, ctx, request, brand_id=brand_id, max_cost_nanos=max_cost_nanos
        )
    except quota.QuotaExceededError as exc:
        raise _quota(exc) from None
    if made.image is None or made.route is None:
        raise _refuse(made)
    if made.image.mime != "image/png":
        raise ProblemError(502, "unexpected_media", f"the provider returned {made.image.mime}")

    asset = await generations.target(
        session, ctx, brand_id, None, f"{photo_asset.title} (cut-out)", [CUTOUT_TAG]
    )
    route = {"provider": made.route.provider, "model": made.route.model}
    version = await _keep(
        session,
        ctx,
        store,
        asset,
        made.image.content,
        {
            "renderer": RENDERER,
            "kind": "cutout",
            "provider": made.route.provider,
            "model": made.route.model,
            "source_asset_id": str(photo_asset.id),
            "source_version_id": str(photo.id),
            "inputs_hash": _key("cutout", {"photo": photo.sha256, "route": route}),
            "generation_id": str(made.generation_id),
            "provider_request_id": made.image.provider_request_id,
            "price_version": gateway.price_version,
            "currency": gateway.currency,
        },
        made.cost_nanos,
        "cut-out",
    )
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
            "kind": "cutout",
            "source_version_id": str(photo.id),
            "provider": made.route.provider,
            "model": made.route.model,
            "generation_id": str(made.generation_id),
            "cost_nanos": made.cost_nanos,
            "currency": gateway.currency,
        },
    )
    await _license(session, ctx, gateway, made.route, asset, photo_asset, shown)
    return Cutout(version, False, made.cost_nanos)


def _colours(look: Look, colour: str | None) -> tuple[str, str] | None:
    """The backdrop of a plain look, top and bottom."""
    if look.kind != "plain":
        if colour is not None:
            raise ProblemError(422, "colour_not_used", "only the colour look takes a colour")
        return None
    if look.key != "colour":
        if colour is not None:
            raise ProblemError(422, "colour_not_used", "only the colour look takes a colour")
        return look.top or "#ffffff", look.bottom or "#ececec"
    if colour is None or not _COLOUR.match(colour.lower()):
        raise ProblemError(422, "colour_required", "give the colour as #rrggbb")
    colour = colour.lower()
    # A touch darker towards the floor, so the product does not float.
    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return colour, f"#{round(r * 0.86):02x}{round(g * 0.86):02x}{round(b * 0.86):02x}"


async def picture(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway | None,
    store: ObjectStore,
    brand_id: UUID,
    source_version_id: UUID,
    cutout_version_id: UUID,
    *,
    look: str,
    shape: Shape = "1:1",
    colour: str | None = None,
    seed: int = 0,
    title: str | None = None,
    tags: list[str] | None = None,
    max_bytes: int,
    max_cost_nanos: int | None = None,
) -> Made:
    """The photo's product in the look, as a new image asset, or the picture already made
    from the same request. The new version is ``verifying``: run ``assets.verify`` after
    the transaction commits."""
    chosen = LOOKS.get(look)
    if chosen is None:
        raise ProblemError(422, "unknown_look", f"a look is one of {', '.join(LOOKS)}")
    if shape not in SIZES:
        raise ProblemError(422, "unknown_shape", f"a shape is one of {', '.join(SIZES)}")
    if not 0 <= seed <= MAX_SEED:
        raise ProblemError(422, "validation_failed", f"the seed is 0 to {MAX_SEED}")
    gateway = _gateway(media, chosen)
    backdrop = _colours(chosen, colour)
    width, height = SIZES[shape]
    today = await licences.today(session, brand_id)
    photo, photo_asset, shown = await _source(session, brand_id, source_version_id, today)
    cut = await session.get(AssetVersion, cutout_version_id)
    made_from = (cut.generation or {}) if cut is not None else {}
    if (
        cut is None
        or cut.brand_id != brand_id
        or cut.status not in ("stored", "verifying")
        or made_from.get("kind") != "cutout"
        or made_from.get("source_version_id") != str(photo.id)
    ):
        raise ProblemError(422, "cutout_unusable", "cut the product out of this photo first")

    facts: dict[str, Any] = {
        "photo": photo.sha256,
        "look": chosen.key,
        "shape": shape,
        "backdrop": list(backdrop) if backdrop else None,
        # A plain look is drawn the same way whatever the seed.
        "seed": seed if chosen.kind == "scene" else 0,
    }
    routes = gateway.edit_routes("inpaint") if chosen.kind == "scene" else ()
    keys = [_key("picture", {**facts, "route": r}) for r in _routes(routes)] or [
        _key("picture", {**facts, "route": None})
    ]
    kept = await generations.kept_version(session, brand_id, keys)
    if kept is not None:
        kept_asset = await session.get(CreativeAsset, kept.asset_id)
        if kept_asset is None:
            raise not_found("asset")
        await audit.record(
            session,
            ctx,
            "asset_version.generation_reused",
            "asset_version",
            kept.id,
            {"brand_id": str(brand_id), "inputs_hash": (kept.generation or {}).get("inputs_hash")},
        )
        return Made(kept_asset, kept, True, 0, gateway.currency)

    cut_bytes = await store.read(cut.storage_key, max_bytes)
    cost, served, generation_id, request_id = 0, None, None, None
    try:
        if backdrop is not None:
            drawn = await photo_stage.plain(cut_bytes, width, height, *backdrop)
        else:
            assert chosen.prompt is not None  # noqa: S101 (LOOKS)
            base, mask = await photo_stage.scene(cut_bytes, width, height)
            request = EditRequest(
                "inpaint",
                SourceImage(base.content, base.mime, base.width, base.height),
                prompt=chosen.prompt,
                mask=mask,
                negative_prompt=_AVOID,
                seed=seed,
            )
            try:
                painted = await gateway.edit(
                    session, ctx, request, brand_id=brand_id, max_cost_nanos=max_cost_nanos
                )
            except quota.QuotaExceededError as exc:
                raise _quota(exc) from None
            if painted.image is None or painted.route is None:
                raise _refuse(painted)
            cost, served, generation_id = painted.cost_nanos, painted.route, painted.generation_id
            request_id = painted.image.provider_request_id
            drawn = await photo_stage.finish(painted.image.content, cut_bytes, width, height)
    except photo_stage.StageError as exc:
        raise _stage(exc) from None

    asset = await generations.target(
        session,
        ctx,
        brand_id,
        None,
        title or f"{photo_asset.title} · {chosen.label}",
        [PICTURE_TAG, chosen.key.replace("_", "-"), *(tags or [])],
    )
    route = {"provider": served.provider, "model": served.model} if served else None
    version = await _keep(
        session,
        ctx,
        store,
        asset,
        drawn.content,
        {
            "renderer": RENDERER,
            "kind": "picture",
            "look": chosen.key,
            "shape": shape,
            "backdrop": list(backdrop) if backdrop else None,
            "prompt": chosen.prompt,
            "negative_prompt": _AVOID if chosen.kind == "scene" else None,
            "seed": facts["seed"],
            "provider": served.provider if served else None,
            "model": served.model if served else None,
            "source_asset_id": str(photo_asset.id),
            "source_version_id": str(photo.id),
            "cutout_version_id": str(cut.id),
            # Who cut the product out, so a picture drawn here from a practice cut-out is a
            # practice file too (apps/web/lib/assets.ts isPractice).
            "cutout_provider": made_from.get("provider"),
            "inputs_hash": _key("picture", {**facts, "route": route}),
            "generation_id": str(generation_id) if generation_id else None,
            "provider_request_id": request_id,
            "price_version": gateway.price_version,
            "currency": gateway.currency,
        },
        cost,
        "studio",
        drawn.mime,
    )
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
            "kind": "picture",
            "look": chosen.key,
            "shape": shape,
            "source_version_id": str(photo.id),
            "provider": served.provider if served else None,
            "model": served.model if served else None,
            "generation_id": str(generation_id) if generation_id else None,
            "cost_nanos": cost,
            "currency": gateway.currency,
        },
    )
    # The cut-out came from the model whatever the look: its route names the licensor.
    licensor = served or MediaRoute(str(made_from.get("provider")), str(made_from.get("model")))
    await _license(session, ctx, gateway, licensor, asset, photo_asset, shown)
    return Made(asset, version, False, cost, gateway.currency)


def video_price(media: MediaGateway | None) -> int | None:
    """What a short video from a picture costs (nanos, ``VIDEO_SECONDS`` at
    ``VIDEO_RESOLUTION``, the first video route); None where video is not turned on."""
    if media is None or not media.video_routes:
        return None
    return media.video_cost(
        media.video_routes[0],
        VideoRequest(prompt="-", seconds=VIDEO_SECONDS, resolution=VIDEO_RESOLUTION),
    )


def video_second_prices(media: MediaGateway | None) -> dict[str, int]:
    """What a second of short video costs (nanos) at each size, on the first video route;
    empty where video is not turned on. A page works out the price of the length and size
    a person picks from it."""
    if media is None or not media.video_routes:
        return {}
    route = media.video_routes[0]
    return {
        size: media.video_cost(route, VideoRequest(prompt="-", seconds=5, resolution=size)) // 5
        for size in VIDEO_RESOLUTIONS
    }


def price_of(media: MediaGateway | None, look: Look) -> tuple[int, int] | None:
    """What a picture in the look costs (nanos) and what cutting a new photo out costs
    once, at the first route's price; None where studio pictures are not turned on."""
    if media is None:
        return None
    cut = media.edit_routes("remove_background")
    paint = media.edit_routes("inpaint")
    if not cut or (look.kind == "scene" and not paint):
        return None
    return (media.price(paint[0]) if look.kind == "scene" else 0), media.price(cut[0])
