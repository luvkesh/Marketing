"""What a channel adaptation shows, as measured (backlog 4.2.2): asset versions turned into
:class:`mos.creative.formats.Media` for the format limits, and copy turned into the
``(field, text)`` pairs the QA checks read."""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.creative.formats import Media, MediaKind
from mos.creative.models import AssetVersion, CreativeAsset


def _kind(mime: str | None) -> MediaKind:
    if mime is not None and mime.startswith("image/"):
        return "image"
    if mime is not None and mime.startswith("video/"):
        return "video"
    return "document"


def media_of(version: AssetVersion) -> Media:
    """What the asset pipeline measured; frame rate and page count are not measured yet."""
    return Media(
        kind=_kind(version.detected_type),
        mime=version.detected_type,
        size_bytes=version.size_bytes,
        width=version.width,
        height=version.height,
        seconds=version.duration_ms / 1000 if version.duration_ms is not None else None,
    )


async def load(
    session: AsyncSession, brand_id: UUID, asset_version_ids: Sequence[UUID]
) -> tuple[list[Media], list[int]]:
    """The media of the versions given, in order, that are stored versions of the brand's
    active assets, and the positions of those that are not."""
    result = await session.execute(
        select(AssetVersion, CreativeAsset)
        .join(CreativeAsset, CreativeAsset.id == AssetVersion.asset_id)
        .where(AssetVersion.id.in_(list(asset_version_ids)))
    )
    rows = {v.id: (v, a) for v, a in result}
    media: list[Media] = []
    unusable: list[int] = []
    for i, version_id in enumerate(asset_version_ids):
        found = rows.get(version_id)
        if (
            found is None
            or found[0].brand_id != brand_id
            or found[0].status != "stored"
            or found[1].status != "active"
        ):
            unusable.append(i)
        else:
            media.append(media_of(found[0]))
    return media, unusable


def copy_texts(copy: Mapping[str, Any]) -> list[tuple[str, str]]:
    """``(field, text)`` pairs, list items as ``field[i]``."""
    pairs: list[tuple[str, str]] = []
    for name, value in copy.items():
        if isinstance(value, list):
            pairs += [(f"{name}[{i}]", str(v)) for i, v in enumerate(value)]
        elif isinstance(value, str):
            pairs.append((name, value))
    return pairs
