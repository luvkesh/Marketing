"""Entity search for the ⌘K command palette (backlog 1.3.3): one brand's records by name.
Read-only; members see only what their permissions and brand access allow."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.search import service as search

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["search"])

Reader = Annotated[BrandScope, Depends(brand_scope("company.read"))]


class SearchHitOut(BaseModel):
    kind: search.Kind
    id: UUID
    title: str
    # A second line: the SKU, the file name, a fact's value, a market's currency.
    detail: str | None
    status: str | None


class SearchOut(BaseModel):
    query: str
    results: list[SearchHitOut]


@router.get("/search", response_model=SearchOut)
async def search_brand(
    s: Reader,
    maker: Maker,
    q: Annotated[str, Query(max_length=search.MAX_QUERY)],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> SearchOut:
    """Products, markets, competitors, audiences, objectives and approved claims (with
    ``company.read``), knowledge documents and confirmed facts (with ``knowledge.read``)
    whose name contains ``q``, best matches first."""
    query = " ".join(q.split())
    if len(query) < search.MIN_QUERY:
        raise ProblemError(
            422, "query_too_short", f"type at least {search.MIN_QUERY} characters to search"
        )
    kinds = frozenset(search.KINDS)
    if "knowledge.read" not in s.ctx.permissions:
        kinds -= search.KNOWLEDGE_KINDS
    async with tenant_session(s.ctx, maker) as session:
        hits = await search.search(session, s.brand_id, query, kinds, limit)
    return SearchOut(
        query=query,
        results=[
            SearchHitOut(kind=h.kind, id=h.id, title=h.title, detail=h.detail, status=h.status)
            for h in hits
        ],
    )
