"""Brand templates as assets and their renders (backlog 4.2.3 part 2, 4.3.2).

A template is a ``template`` asset; each version keeps one ``Layout`` as canonical JSON in
object storage (``stored`` at once: the bytes are the app's own serialization of a validated
layout, so there is nothing to scan). Saving the layout the brand already keeps returns that
version (``reused``).

A render fills a template version's slots with texts and the brand's stored image and logo
versions. The request is keyed by the template version's bytes, the texts and the input
versions' bytes (``inputs_hash``): when the brand keeps a render with that key (stored or
being checked) it is returned and nothing is drawn. Otherwise it is drawn as a PNG or JPEG
(Instagram takes only JPEG) in the sandboxed renderer (``templates.render``), stored as
version 1 of a new image asset with origin ``rendered``, and goes through the upload checks
(``assets.verify``). Its editable source (layout, texts and input versions) is kept next to
it, and ``generation`` records the template, inputs, key and the contrast findings that QA
reads.

Inputs must be usable on the day: stored versions of the brand's active assets, a logo
asset in a logo slot and an image in an image slot, each with a licence valid today. The
render's asset gets a licence with basis ``owned`` that starts and ends with its inputs'.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Final
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import assets, licences, templates
from mos.creative.models import AssetVersion, CreativeAsset

TEMPLATE_TYPE: Final = "application/json"
MAX_LAYOUT_BYTES: Final = 256 * 1024
RENDERER: Final = "mos.creative.render@1"
USABLE_LICENCES: Final = ("valid", "expiring")
NOT_STORED: Final = "Asset version not stored, or its asset archived"
EXTENSIONS: Final = {"image/png": "png", "image/jpeg": "jpg"}
ARTICLE: Final = {"image": "an image", "logo": "a logo"}


def canonical(layout: templates.Layout) -> bytes:
    data = layout.model_dump(mode="json")
    # A text slot in the default font is kept as it was before slots had a font, so layouts
    # saved earlier keep their bytes (and are found again when saved again).
    for slot in data["slots"]:
        if slot.get("kind") == "text" and slot.get("font") == "default":
            del slot["font"]
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


@dataclass(frozen=True)
class Saved:
    asset: CreativeAsset
    version: AssetVersion
    reused: bool


@dataclass(frozen=True)
class Made:
    asset: CreativeAsset
    version: AssetVersion
    reused: bool
    findings: list[dict[str, str]]


async def _new_asset(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    kind: str,
    title: str | None,
    tags: list[str],
) -> CreativeAsset:
    if title is None or not title.strip():
        raise ProblemError(422, "title_required", "name the new asset")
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


async def save_template(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    brand_id: UUID,
    layout: templates.Layout,
    *,
    asset_id: UUID | None = None,
    title: str | None = None,
    tags: list[str] | None = None,
) -> Saved:
    """Keeps the layout as the next version of the template ``asset_id`` (or version 1 of a
    new template named ``title``), or returns the brand's version with the same layout."""
    data = canonical(layout)
    digest = hashlib.sha256(data).hexdigest()
    kept = await session.scalar(
        select(AssetVersion).where(
            AssetVersion.brand_id == brand_id,
            AssetVersion.status == "stored",
            AssetVersion.sha256 == digest,
        )
    )
    if kept is not None:
        asset = await session.get(CreativeAsset, kept.asset_id)
        if asset is None:
            raise not_found("asset")
        return Saved(asset, kept, True)
    if asset_id is not None:
        found = await session.get(CreativeAsset, asset_id, with_for_update=True)
        if found is None or found.brand_id != brand_id:
            raise not_found("asset")
        if found.kind != "template":
            raise ProblemError(422, "not_a_template", "the asset is not a template")
        if found.status != "active":
            raise ProblemError(409, "asset_archived", "restore the asset before adding a version")
        asset = found
    else:
        asset = await _new_asset(session, ctx, brand_id, "template", title, tags or [])
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == asset.id)
    )
    actor_type, actor_id = assets.actor(ctx)
    version_id = uuid7()
    now = datetime.now(UTC)
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        asset_id=asset.id,
        version=(last or 0) + 1,
        origin="uploaded",
        status="stored",
        filename=f"template-{version_id.hex[-8:]}.json",
        declared_type=TEMPLATE_TYPE,
        detected_type=TEMPLATE_TYPE,
        size_bytes=len(data),
        storage_key=assets.storage_key(ctx.org_id, brand_id, asset.id, version_id),
        sha256=digest,
        width=layout.width,
        height=layout.height,
        similar_to=[],
        scan_status="not_scanned",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=now,
        verified_at=now,
    )
    session.add(version)
    await session.flush()
    await store.put_once(version.storage_key, data, TEMPLATE_TYPE)
    await audit.record(
        session,
        ctx,
        "asset_version.template_saved",
        "asset_version",
        version.id,
        {
            "brand_id": str(brand_id),
            "asset_id": str(asset.id),
            "version": version.version,
            "slots": len(layout.slots),
        },
    )
    return Saved(asset, version, False)


async def layout_of(
    session: AsyncSession, store: ObjectStore, brand_id: UUID, version_id: UUID
) -> tuple[AssetVersion, CreativeAsset, templates.Layout]:
    """A stored template version of the brand and its layout."""
    version = await assets.get_version(session, brand_id, version_id)
    asset = await session.get(CreativeAsset, version.asset_id)
    if asset is None or asset.kind != "template" or version.status != "stored":
        raise not_found("template version")
    data = await store.read(version.storage_key, MAX_LAYOUT_BYTES)
    try:
        return version, asset, templates.Layout.model_validate_json(data)
    except ValidationError:
        raise ProblemError(500, "template_unreadable", "the stored layout is invalid") from None


def inputs_hash(
    template_sha256: str,
    texts: dict[str, str],
    images: dict[str, str],
    output_format: templates.OutputFormat = "png",
) -> str:
    """The key of a render: the template's bytes, the texts, each slot's image bytes and
    the output format."""
    canonical_inputs = json.dumps(
        {
            "renderer": RENDERER,
            "template": template_sha256,
            "texts": texts,
            "images": images,
            "output_format": output_format,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical_inputs.encode()).hexdigest()


async def _inputs(
    session: AsyncSession,
    brand_id: UUID,
    layout: templates.Layout,
    images: dict[str, UUID],
    today: date,
) -> tuple[dict[str, AssetVersion], list[dict[str, str]], list[licences.Shown]]:
    """The input versions by slot, the problems with them, and their licence states."""
    kinds = {
        s.name: ("logo" if isinstance(s, templates.LogoSlot) else "image")
        for s in layout.slots
        if isinstance(s, templates.ImageSlot | templates.LogoSlot)
    }
    slots = [slot for slot in images if slot in kinds]
    rows = await session.execute(
        select(AssetVersion, CreativeAsset)
        .join(CreativeAsset, CreativeAsset.id == AssetVersion.asset_id)
        .where(AssetVersion.id.in_([images[s] for s in slots]))
    )
    found = {v.id: (v, a) for v, a in rows}
    usable: dict[str, AssetVersion] = {}
    problems: list[dict[str, str]] = []
    for slot in slots:
        pair = found.get(images[slot])
        if pair is None or pair[0].brand_id != brand_id:
            problems.append({"slot": slot, "rule": "No such asset version for this brand"})
        elif pair[0].status != "stored" or pair[1].status != "active":
            problems.append(
                {"slot": slot, "rule": "Asset version not stored, or its asset archived"}
            )
        elif pair[1].kind != kinds[slot]:
            problems.append({"slot": slot, "rule": f"The slot takes {ARTICLE[kinds[slot]]}"})
        else:
            usable[slot] = pair[0]
    ids = [usable[s].id for s in slots if s in usable]
    shown = await licences.shown(session, brand_id, ids, today)
    for s in shown:
        if s.state not in USABLE_LICENCES:
            slot = next(k for k in slots if k in usable and usable[k].id == ids[s.position])
            problems.append({"slot": slot, "rule": f"Licence {s.state.replace('_', ' ')} today"})
    return usable, problems, shown


async def _kept_render(session: AsyncSession, brand_id: UUID, key: str) -> AssetVersion | None:
    found: AssetVersion | None = await session.scalar(
        select(AssetVersion)
        .where(
            AssetVersion.brand_id == brand_id,
            AssetVersion.origin == "rendered",
            AssetVersion.status.in_(("stored", "verifying")),
            AssetVersion.generation["inputs_hash"].astext == key,
        )
        .order_by(AssetVersion.created_at.desc())
        .limit(1)
    )
    return found


async def render(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    brand_id: UUID,
    template_version_id: UUID,
    texts: dict[str, str],
    images: dict[str, UUID],
    *,
    title: str | None,
    tags: list[str] | None = None,
    max_image_bytes: int,
    output_format: templates.OutputFormat = "png",
) -> Made:
    """Draws the template with the inputs as a new image asset, or returns the brand's
    render of the same inputs. The new version is ``verifying``: run ``assets.verify``
    after the transaction commits."""
    template, template_asset, layout = await layout_of(
        session, store, brand_id, template_version_id
    )
    texts = {k: v.strip() for k, v in texts.items() if v.strip()}
    try:
        templates.check_inputs(layout, texts, images)
    except templates.RenderError as exc:
        raise ProblemError(
            422, exc.code, "the inputs do not fit the template", exc.detail
        ) from None
    today = await licences.today(session, brand_id)
    usable, problems, shown = await _inputs(session, brand_id, layout, images, today)
    if problems:
        raise ProblemError(422, "inputs_unusable", "an image cannot be used", problems)
    key = inputs_hash(
        template.sha256 or "",
        texts,
        {s: v.sha256 or "" for s, v in sorted(usable.items())},
        output_format,
    )
    kept = await _kept_render(session, brand_id, key)
    if kept is not None:
        asset = await session.get(CreativeAsset, kept.asset_id)
        if asset is None:
            raise not_found("asset")
        await audit.record(
            session,
            ctx,
            "asset_version.render_reused",
            "asset_version",
            kept.id,
            {"brand_id": str(brand_id), "inputs_hash": key},
        )
        return Made(asset, kept, True, list((kept.generation or {}).get("findings", [])))

    data = {
        slot: await store.read(version.storage_key, max_image_bytes)
        for slot, version in usable.items()
    }
    try:
        drawn = await templates.render(layout, texts, data, output_format=output_format)
    except templates.RenderError as exc:
        raise ProblemError(422, exc.code, "the template could not be drawn", exc.detail) from None
    findings = [{"slot": f.slot, "rule": f.rule} for f in drawn.findings]

    asset = await _new_asset(session, ctx, brand_id, "image", title, tags or [])
    actor_type, actor_id = assets.actor(ctx)
    version_id = uuid7()
    storage_key = assets.storage_key(ctx.org_id, brand_id, asset.id, version_id)
    source_key = storage_key.removesuffix("/original") + "/source.json"
    input_ids = {slot: str(version.id) for slot, version in sorted(usable.items())}
    logo_slots = {s.name for s in layout.slots if isinstance(s, templates.LogoSlot)}
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        asset_id=asset.id,
        version=1,
        origin="rendered",
        status="verifying",
        filename=f"rendered-{version_id.hex[-8:]}.{EXTENSIONS[drawn.mime]}",
        declared_type=drawn.mime,
        size_bytes=len(drawn.content),
        storage_key=storage_key,
        editable_source_storage_key=source_key,
        similar_to=[],
        generation={
            "renderer": RENDERER,
            "template_asset_id": str(template_asset.id),
            "template_version_id": str(template.id),
            "template_version": template.version,
            "texts": texts,
            "images": input_ids,
            "logo": any(slot in usable for slot in logo_slots),
            "output_format": output_format,
            "inputs_hash": key,
            "findings": findings,
        },
        cost_nanos=0,
        scan_status="pending",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    source: dict[str, Any] = {
        "layout": layout.model_dump(mode="json"),
        "texts": texts,
        "images": input_ids,
    }
    await store.put_once(source_key, json.dumps(source, sort_keys=True).encode(), TEMPLATE_TYPE)
    await store.put_once(storage_key, drawn.content, drawn.mime)
    await audit.record(
        session,
        ctx,
        "asset_version.rendered",
        "asset_version",
        version.id,
        {
            "brand_id": str(brand_id),
            "asset_id": str(asset.id),
            "template_version_id": str(template.id),
            "images": input_ids,
            "findings": len(findings),
        },
    )
    starts = [s.starts_on for s in shown if s.starts_on is not None]
    ends = [s.expires_on for s in shown if s.expires_on is not None]
    await licences.record(
        session,
        ctx,
        brand_id,
        asset.id,
        licences.Terms(
            basis="owned",
            terms=(
                f"Rendered from the brand's template {template_asset.title!r} "
                f"(version {template.version}); the licences of the images it uses apply."
            ),
            starts_on=max(starts) if starts else None,
            expires_on=min(ends) if ends else None,
        ),
    )
    return Made(asset, version, False, findings)
