"""An asset version's QA history (backlog 4.6.1, P4 exit criterion 3): the QA reviews of
every adaptation version that shows it, newest first, with where it is shown. Reading needs
``brand.read``; another brand's or organization's version is not found."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, team
from tests.test_channel_adaptations import adapt, approved_master, move, stored_image
from tests.test_qa_reviews import prohibit

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def history(t: Team, version_id: str, who: str = "viewer") -> list[dict[str, Any]]:
    r = await t.call(who, "GET", f"/asset-versions/{version_id}/qa-history")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def test_an_asset_version_lists_the_qa_of_every_adaptation_showing_it(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    master = await approved_master(t)
    hills = await stored_image(t, test_db, 1080, 1350)
    beach = await stored_image(t, test_db, 1200, 1200)
    unused = await stored_image(t, test_db, 1200, 1200)

    post = await adapt(t, master, asset_version_ids=[hills], copy={"text": "Hills in the rain"})
    assert post.status_code == 201, post.text
    assert (await move(t, "marketer", post.json(), "in_qa")).status_code == 200
    await prohibit(t, "rain")
    linkedin = await adapt(
        t,
        master,
        channel="linkedin",
        asset_version_ids=[beach, hills],
        copy={"text": "Monsoon rain on the hills"},
    )
    assert linkedin.status_code == 201, linkedin.text
    assert (await move(t, "marketer", linkedin.json(), "in_qa")).status_code == 200
    # Checked again once the prohibited term exists: the post now fails too.
    body = {"subject_type": "channel_adaptation", "subject_id": post.json()["id"]}
    assert (await t.call("marketer", "POST", "/qa-reviews", body)).status_code == 201

    shown = await history(t, hills)
    assert [(h["channel"], h["format"], h["position"], h["review"]["outcome"]) for h in shown] == [
        ("instagram", "post", 0, "failed"),
        ("linkedin", "post", 1, "failed"),
        ("instagram", "post", 0, "passed"),
    ]
    assert shown[0]["adaptation_version"] == 1
    assert shown[0]["adaptation_status"] == "in_qa"
    rules = {
        f["rule"]
        for c in shown[1]["review"]["checks"]
        for f in c["findings"]
        if c["check"] == "prohibited_terms"
    }
    assert rules == {'Prohibited term "rain"'}
    assert [h["channel"] for h in await history(t, beach)] == ["linkedin"]
    assert await history(t, unused) == []

    # Not found for another organization, or for an id that is not an asset version.
    stranger = new_sub()
    await new_org(client, stranger)
    r = await client.get(f"{t.base}/asset-versions/{hills}/qa-history", headers=auth(stranger))
    assert r.status_code in (403, 404), r.text
    r = await t.call("viewer", "GET", f"/asset-versions/{post.json()['id']}/qa-history")
    assert r.status_code == 404, r.text
