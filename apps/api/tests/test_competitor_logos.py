"""A competitor's logo read from its own home page (setup, Competitors page)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from mos.competitors import logos
from mos.research.brand_facts import BrandFacts, FactsError, Logo
from mos.research.fetch import FetchRefusedError, Page
from tests.conftest import DbHandles
from tests.helpers import auth, first_brand, make_client, new_org, new_sub


def _facts(*found: tuple[str, str]) -> BrandFacts:
    return BrandFacts(logos=[Logo(url=u, kind=k) for k, u in found])


class _Pages:
    def __init__(self, fail: Exception | None = None) -> None:
        self.asked: list[str] = []
        self.fail = fail

    async def fetch(self, url: str) -> Page:
        self.asked.append(url)
        if self.fail:
            raise self.fail
        return Page(url, "text/html", "utf-8", b"<html></html>", datetime.now(UTC), "203.0.113.9")


@pytest.fixture(autouse=True)
def _fresh() -> None:
    logos.forget()


def test_best_prefers_the_square_phone_icon_and_https_only() -> None:
    facts = _facts(
        ("jsonld", "https://rival.com/wordmark.png"),
        ("icon", "https://rival.com/favicon.ico"),
        ("touch_icon", "http://rival.com/plain.png"),
        ("touch_icon", "https://cdn.rival.com/192.png"),
    )
    assert logos.best(facts) == "https://cdn.rival.com/192.png"
    assert logos.best(
        _facts(("icon", "https://rival.com/a.ico"), ("jsonld", "https://rival.com/l.png"))
    ) == ("https://rival.com/l.png")
    assert logos.best(_facts(("touch_icon", "data:image/png;base64,AA"))) is None
    assert logos.best(BrandFacts()) is None


async def test_find_reads_the_home_page_once_a_day() -> None:
    pages = _Pages()
    clock = [1000.0]

    async def read(data: bytes, url: str, mode: str) -> BrandFacts:
        return _facts(("touch_icon", "https://rival.com/icon.png"))

    def now() -> float:
        return clock[0]

    assert (
        await logos.find(pages, "rival.com", read_facts=read, now=now)
        == "https://rival.com/icon.png"
    )
    assert (
        await logos.find(pages, "rival.com", read_facts=read, now=now)
        == "https://rival.com/icon.png"
    )
    assert pages.asked == ["https://rival.com/"]
    clock[0] += logos.FOUND_SECONDS + 1
    await logos.find(pages, "rival.com", read_facts=read, now=now)
    assert len(pages.asked) == 2


@pytest.mark.parametrize("fail", [FetchRefusedError("robots_disallowed"), None])
async def test_a_site_that_cannot_be_read_gives_none(fail: Exception | None) -> None:
    async def read(data: bytes, url: str, mode: str) -> BrandFacts:
        raise FactsError("facts_timeout")

    assert await logos.find(_Pages(fail), "rival.com", read_facts=read) is None


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_logo_route(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    async def find(fetcher: object, domain: str) -> str | None:
        asked.append(domain)
        return f"https://{domain}/apple-touch-icon.png"

    monkeypatch.setattr(logos, "find", find)
    owner = new_sub()
    org = await new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}/brands/{await first_brand(client, owner, org['id'])}"
    h = auth(owner)
    rival = (
        await client.post(
            f"{base}/competitors", json={"name": "Rival", "domains": ["rival.com"]}, headers=h
        )
    ).json()
    bare = (await client.post(f"{base}/competitors", json={"name": "No site"}, headers=h)).json()
    got = await client.get(f"{base}/competitors/{rival['id']}/logo", headers=h)
    assert (got.status_code, got.json()) == (200, {"url": "https://rival.com/apple-touch-icon.png"})
    none = await client.get(f"{base}/competitors/{bare['id']}/logo", headers=h)
    assert none.json() == {"url": None}
    assert asked == ["rival.com"]
    # Another business cannot read this competitor's logo, even through its own brand.
    other = new_sub()
    other_org = await new_org(client, other)
    other_base = (
        f"/api/v1/orgs/{other_org['id']}/brands/{await first_brand(client, other, other_org['id'])}"
    )
    assert (
        await client.get(f"{other_base}/competitors/{rival['id']}/logo", headers=auth(other))
    ).status_code == 404
    assert (
        await client.get(f"{base}/competitors/{rival['id']}/logo", headers=auth(other))
    ).status_code in (403, 404)
