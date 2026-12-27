from collections.abc import AsyncIterator
from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.connectors import registry
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    PermanentError,
    Publishing,
    TransientError,
)
from mos.connectors.simulated.publishing import PUBLISHING, SimulatedPublisher
from mos.core.storage import S3ObjectStore
from mos.planning.calendar import CHANNEL_FORMATS
from mos.publishing.capabilities import mode_for, placements
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_api_governance import Org
from tests.test_api_integrations import make_org


def account(ref: str = "demo-ig", realm: str = "demo") -> Account:
    return Account(uuid4(), uuid4(), ref, realm)  # type: ignore[arg-type]


def action(key: str, action_type: str = "content.publish", **payload: object) -> ApprovedAction:
    body = {"format": "post", "copy": {"text": "Monsoon fares to Goa"}, **payload}
    return ApprovedAction(uuid4(), action_type, body, "hash", key)


def test_every_placement_has_an_answer() -> None:
    listed = placements()
    expected = {(c, f) for c, formats in CHANNEL_FORMATS.items() for f in formats}
    assert {(s.channel, s.format) for s in listed} == expected
    by = {(s.channel, s.format, s.platform): s for s in listed}
    assert by[("instagram", "post", "simulated_instagram")].mode == "api"
    article = by[("linkedin", "article", "simulated_linkedin")]
    assert (article.mode, article.reason) == (
        "assisted",
        "LinkedIn's API cannot publish long-form articles; a person posts it.",
    )
    # The real Meta connectors publish by API (each account still needs the sign-in's
    # publishing permissions); Facebook stories are posted by a person.
    real = by[("instagram", "post", "instagram")]
    assert (real.mode, real.simulated, real.reason) == ("api", False, "")
    assert by[("facebook", "reel", "facebook_pages")].mode == "api"
    story = by[("facebook", "story", "facebook_pages")]
    assert (story.mode, story.reason) == (
        "assisted",
        "Facebook stories are not published by API here yet; a person posts it.",
    )
    # The WhatsApp twin submits templates; broadcasts through it are not built yet.
    whatsapp = by[("whatsapp", "broadcast", "simulated_whatsapp")]
    assert (whatsapp.mode, whatsapp.reason) == (
        "assisted",
        "Publishing to WhatsApp by API is not built yet; a person posts it.",
    )
    assert all(s.reason for s in listed if s.mode == "assisted")
    assert all(not s.reason for s in listed if s.mode == "api")


def test_a_missing_scope_means_a_person_posts_it() -> None:
    twin = registry.get("simulated_instagram").profile
    needs = replace(twin, publishing=replace(PUBLISHING["instagram"], scopes=("publish",)))
    assert mode_for(needs, "post", ("publish", "read")) == ("api", "")
    mode, reason = mode_for(needs, "post", ("read",))
    assert mode == "assisted"
    assert reason.startswith("The Instagram sign-in did not allow publish.")
    assert mode_for(needs, "newsletter")[0] == "assisted"


def test_twins_mirror_the_platforms() -> None:
    for channel, publishing in PUBLISHING.items():
        profile = registry.get(f"simulated_{channel}").profile
        assert (profile.channel, profile.simulated, profile.publishing) == (
            channel,
            True,
            publishing,
        )
        assert {f.format for f in publishing.formats} == set(CHANNEL_FORMATS[channel])
        assert ("content.delete" in profile.actions) == publishing.deletes
        assert ("content.edit_published" in profile.actions) == publishing.edits
    assert isinstance(PUBLISHING["x"], Publishing)
    assert PUBLISHING["x"].post_cost_nanos == 15_000_000


async def test_a_twin_makes_a_new_post_for_every_send() -> None:
    twin = SimulatedPublisher("instagram")
    acct = account()
    first = await twin.execute(acct, action("pub-1"))
    again = await twin.execute(acct, action("pub-1"))
    assert first.status == again.status == "succeeded"
    assert first.platform_ref != again.platform_ref
    assert twin.sent("demo-ig", "pub-1") == 2
    assert twin.posts("demo-ig", "pub-1") == [first.platform_ref, again.platform_ref]
    verified = await twin.verify_execution(acct, action("pub-1"), first)
    assert verified.verified
    assert verified.url == f"https://simulated.invalid/instagram/{first.platform_ref}"
    found = await twin.find_published(acct, action("pub-1"))
    assert found is not None
    assert found.platform_ref == first.platform_ref


async def test_lost_answers_and_lost_sends() -> None:
    twin = SimulatedPublisher("x")
    acct = account("demo-x")
    # The post is made but the answer is lost: reading finds it.
    lost_answer = await twin.execute(acct, action("a", simulate="unknown"))
    assert (lost_answer.status, lost_answer.platform_ref) == ("unknown", None)
    found = await twin.find_published(acct, action("a"))
    assert found is not None
    assert found.status == "succeeded"
    # The first send never arrived: reading finds nothing, and the retry posts once.
    lost = await twin.execute(acct, action("b", simulate="lost_once"))
    assert lost.status == "unknown"
    assert await twin.find_published(acct, action("b")) is None
    retried = await twin.execute(acct, action("b", simulate="lost_once"))
    assert retried.status == "succeeded"
    assert len(twin.posts("demo-x", "b")) == 1
    with pytest.raises(TransientError):
        await twin.execute(acct, action("c", simulate="transient_once"))
    assert twin.posts("demo-x", "c") == []
    assert (await twin.execute(acct, action("c", simulate="transient_once"))).status == (
        "succeeded"
    )
    refused = await twin.execute(acct, action("d", simulate="fail"))
    assert (refused.status, refused.error) == ("failed", "simulated rejection")


async def test_edits_deletes_and_refusals() -> None:
    twin = SimulatedPublisher("facebook")
    acct = account("demo-fb")
    made = await twin.execute(acct, action("p"))
    ref = made.platform_ref
    edit = action("e", "content.edit_published", platform_ref=ref, copy={"text": "New"})
    assert (await twin.execute(acct, edit)).status == "succeeded"
    assert (await twin.verify_execution(acct, edit, made)).verified
    delete = action("d", "content.delete", platform_ref=ref)
    deleted = await twin.execute(acct, delete)
    assert (await twin.verify_execution(acct, delete, deleted)).verified
    assert not (await twin.read_post(acct, str(ref))).exists
    assert twin.posts("demo-fb") == []

    instagram = SimulatedPublisher("instagram")
    with pytest.raises(PermanentError, match=r"does not support content\.edit_published"):
        await instagram.execute(acct, edit)
    with pytest.raises(PermanentError, match="does not publish live by API"):
        await SimulatedPublisher("youtube").execute(acct, action("l", format="live"))
    with pytest.raises(PermanentError, match="no such post"):
        await twin.execute(account("other"), action("x", "content.delete", platform_ref=ref))
    with pytest.raises(AuthExpiredError):
        await twin.execute(account("demo:auth_expired"), action("q"))
    with pytest.raises(PermanentError, match="demo realm"):
        await twin.execute(account(realm="live"), action("r"))


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.mark.integration
async def test_publishing_capabilities_api(client: AsyncClient) -> None:
    org: Org = await make_org(client)
    headers = auth(org.owner)
    r = await client.get(f"{org.base}/publishing/placements", headers=headers)
    assert r.status_code == 200
    assert {"channel": "x", "format": "thread", "platform": "simulated_x"} | {
        "simulated": True,
        "mode": "api",
        "reason": "",
    } in r.json()
    r = await client.get(f"{org.base}/publishing/platforms", headers=headers)
    (yt,) = [p for p in r.json() if p["platform"] == "simulated_youtube"]
    assert (yt["publishing"]["project_daily_cap"], yt["channel"]) == (100, "youtube")
    (ga4,) = [p for p in r.json() if p["platform"] == "ga4"]
    assert ga4["publishing"] is None

    accounts = f"{org.base}/brands/{org.brand_id}/publishing/accounts"
    assert (await client.get(accounts, headers=headers)).json() == []
    made = await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations",
        json={"platform": "simulated_linkedin", "account_ref": "demo-li", "display_name": "Li"},
        headers=headers,
    )
    assert made.status_code == 201, made.text
    (listed,) = (await client.get(accounts, headers=headers)).json()
    assert (listed["account_id"], listed["channel"], listed["data_realm"]) == (
        made.json()["id"],
        "linkedin",
        "demo",
    )
    modes = {f["format"]: f["mode"] for f in listed["formats"]}
    assert modes == {"post": "api", "article": "assisted", "video": "api", "document": "api"}

    other = await make_org(client)
    r = await client.get(
        f"{org.base}/brands/{org.brand_id}/publishing/accounts", headers=auth(other.owner)
    )
    assert r.status_code in (403, 404)
    assert UUID(listed["account_id"])
