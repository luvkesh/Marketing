"""Entity search for the command palette (backlog 1.3.3): one brand's records by name,
best matches first, only within what the caller may read."""

from collections.abc import AsyncIterator
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.audience.models import AudienceSegment
from mos.brand import service as brand_service
from mos.catalog.models import Competitor, Market, Product
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.knowledge import facts
from mos.knowledge.models import KnowledgeDocument
from mos.objectives.models import BusinessObjective
from mos.search.service import contains, rank, shorten
from mos.tenancy.models import Brand
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_api_governance import Org
from tests.test_execution_tokens import make_org

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def seed(test_db: DbHandles, org: Org, brand_id: UUID, word: str = "Goa") -> None:
    """One record of every kind whose name has ``word`` in it."""
    ctx = org.ctx()
    o, b = org.org_id, brand_id
    async with tenant_session(ctx, test_db.app_maker) as session:
        session.add_all(
            [
                Product(organization_id=o, brand_id=b, sku=f"{word.upper()}-01",
                        name=f"{word} beach holiday", currency="INR"),
                Product(organization_id=o, brand_id=b, sku="DEL-02", name="Delhi city break",
                        currency="INR"),
                Market(organization_id=o, brand_id=b, country="IN", region=word, currency="INR"),
                Competitor(organization_id=o, brand_id=b, name=f"{word} Trips Ltd"),
                BusinessObjective(organization_id=o, brand_id=b, name=f"Grow {word} bookings",
                                  category="sales", priority=1, timeframe_start=date(2027, 1, 1),
                                  timeframe_end=date(2027, 6, 30)),
                AudienceSegment(organization_id=o, brand_id=b, name=f"{word} families",
                                definition={}),
                KnowledgeDocument(id=uuid7(), organization_id=o, brand_id=b,
                                  title=f"{word} fare sheet", filename="fares.pdf",
                                  declared_type="application/pdf",
                                  detected_type="application/pdf", size_bytes=10,
                                  sha256="0" * 64, storage_key=f"k/{uuid7()}", status="ready",
                                  scan_status="clean"),
            ]
        )  # fmt: skip
        await facts.confirm(session, ctx, b, "top_route", f"Mumbai to {word}", None)
        await facts.propose(session, ctx, b, "new_route", f"Pune to {word}", source_ref=None,
                            rationale="draft")  # fmt: skip
        await brand_service.create_claim(
            session, ctx, b, {"claim_text": f"Lowest {word} fares, guaranteed",
                              "no_evidence_acknowledged": True},
        )  # fmt: skip


async def find(
    client: AsyncClient,
    org: Org,
    q: str,
    sub: str | None = None,
    brand: UUID | None = None,
    **p: Any,
) -> Any:
    r = await client.get(
        f"/api/v1/orgs/{org.org_id}/brands/{brand or org.brand_id}/search",
        params={"q": q, **p},
        headers=auth(sub or org.owner),
    )
    return r


def test_ranking_and_patterns() -> None:
    titles = ("Goa", "Goan food", "Trip to Goa", "Pagoa")
    assert [rank(t, "goa") for t in titles] == [0, 1, 2, 3]
    # Wildcards in the query are literal.
    assert contains("50%_off\\") == "%50\\%\\_off\\\\%"
    assert shorten("a  b\nc") == "a b c"
    assert shorten("x" * 200, 10) == "x" * 9 + "…"


async def test_finds_every_kind_by_name_best_first(client: AsyncClient, test_db: DbHandles) -> None:
    org = await make_org(client)
    await seed(test_db, org, org.brand_id)
    r = await find(client, org, "  goa ")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["query"] == "goa"
    found = {(h["kind"], h["title"]) for h in body["results"]}
    assert found == {
        ("market", "Goa, IN"),
        ("product", "Goa beach holiday"),
        ("objective", "Grow Goa bookings"),
        ("document", "Goa fare sheet"),
        ("audience", "Goa families"),
        ("claim", "Lowest Goa fares, guaranteed"),
        ("fact", "top_route"),
        ("competitor", "Goa Trips Ltd"),
    }
    # Names that start with the query come before names that merely contain it.
    titles = [h["title"] for h in body["results"]]
    assert titles.index("Goa beach holiday") < titles.index("Grow Goa bookings")
    product = next(h for h in body["results"] if h["kind"] == "product")
    assert (product["detail"], product["status"]) == ("SKU GOA-01", "active")
    fact = next(h for h in body["results"] if h["kind"] == "fact")
    assert fact["detail"] == '"Mumbai to Goa"'  # confirmed only: the proposed fact is left out
    # SKUs match too, a limit applies, and nothing matches nonsense.
    del_hits = (await find(client, org, "del-0")).json()["results"]
    assert [h["title"] for h in del_hits] == ["Delhi city break"]
    assert len((await find(client, org, "goa", limit=3)).json()["results"]) == 3
    assert (await find(client, org, "zzzz")).json()["results"] == []
    # A literal percent sign is not a wildcard.
    assert (await find(client, org, "%%")).json()["results"] == []


async def test_short_and_long_queries_are_refused(client: AsyncClient) -> None:
    org = await make_org(client)
    short = await find(client, org, " g ")
    assert (short.status_code, short.json()["code"]) == (422, "query_too_short")
    assert (await find(client, org, "g" * 101)).status_code == 422
    assert (await find(client, org, "goa", limit=21)).status_code == 422


async def test_search_stays_in_one_brand_and_one_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org, other = await make_org(client), await make_org(client)
    second_brand = uuid7()
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        session.add(Brand(id=second_brand, organization_id=org.org_id, name="Second brand"))
    await seed(test_db, org, second_brand, word="Kerala")
    await seed(test_db, other, other.brand_id, word="Kerala")
    # Neither the organization's other brand nor another organization shows up.
    assert (await find(client, org, "kerala")).json()["results"] == []
    assert len((await find(client, org, "kerala", brand=second_brand)).json()["results"]) == 8
    # Another organization's member cannot search this one at all.
    assert (await find(client, org, "kerala", sub=other.owner)).status_code == 404
    # A member limited to the second brand cannot search the first.
    marketer, _ = await add_member(
        test_db, org.org_id, org.owner_id, "marketer", brand_ids=[second_brand]
    )
    assert (await find(client, org, "kerala", sub=marketer)).status_code == 404
    limited = await find(client, org, "kerala", sub=marketer, brand=second_brand)
    assert limited.status_code == 200
    assert len(limited.json()["results"]) == 8
