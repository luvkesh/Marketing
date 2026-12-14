"""Format limits (backlog 4.2.1): what each channel format accepts, from the platforms'
documentation, with the sources and the day they were read. Reading needs ``brand.read``."""

from typing import Annotated

from fastapi import APIRouter, Depends

from mos.api.deps import BrandScope, brand_scope
from mos.creative import formats
from mos.creative.formats import FormatLimits

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["creative"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]


@router.get("/format-limits", response_model=list[FormatLimits])
async def format_limits(s: Read) -> list[FormatLimits]:
    """Every calendar channel format, in the calendar's order: its text, hashtag, mention and
    media limits, notes, sources, or why it has none."""
    del s
    return formats.ordered()
