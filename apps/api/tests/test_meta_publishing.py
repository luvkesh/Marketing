"""Publishing to a Facebook Page and an Instagram account (Graph API, read 2026-12-27; links
on the connector profiles and in their README.md files), against a stand-in Graph API
(``mos.connectors.meta_twin``). No test reaches Meta."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from mos.connectors import oauth, registry
from mos.connectors.facebook_pages import FacebookPages
from mos.connectors.instagram import Instagram
from mos.connectors.meta_api import GraphApi
from mos.connectors.meta_publish import UNCHECKABLE
from mos.connectors.meta_twin import IG, PAGE, PAGE_TOKEN, USER_TOKEN, MetaTwin
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    TransientError,
)
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import ObjectStore, S3ObjectStore
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.publishing import engine
from mos.publishing.capabilities import mode_for
from mos.vault import service as vault
from mos.vault.keys import build_opener, build_sealer
from tests.conftest import DbHandles
from tests.connector_conformance import approved, check_profile, check_publish, demo_account
from tests.helpers import make_client
from tests.test_calendar import team
from tests.test_meta_pages import SETTINGS
from tests.test_publications import approved_adaptation, connect

JPEG = ("image/jpeg", "https://files.example.org/a.jpg?X-Amz-Signature=1")
PNG = ("image/png", "https://files.example.org/b.png?X-Amz-Signature=2")
MP4 = ("video/mp4", "https://files.example.org/c.mp4?X-Amz-Signature=3")


def page() -> Account:
    return replace(demo_account(PAGE), access_token=SecretStr(USER_TOKEN))


def ig_account() -> Account:
    return replace(demo_account(IG), access_token=SecretStr(USER_TOKEN))


def post(
    fmt: str, *files: tuple[str, str], text: str = "Monsoon fares to Goa", key: str = "pub-1"
) -> ApprovedAction:
    media = [{"asset_version_id": str(uuid4()), "sha256": "0" * 64, "mime": m} for m, _ in files]
    action = approved(
        "content.publish",
        key=key,
        publication_id=key,
        format=fmt,
        copy={"text": text} if text else {},
        media=media,
    )
    return replace(action, media_urls=tuple(u for _, u in files))


async def no_sleep(seconds: float) -> None:
    return None


def instagram(twin: MetaTwin) -> Instagram:
    return Instagram(twin.client(), sleep=no_sleep)


# Facebook Pages


async def test_facebook_passes_the_conformance_kit() -> None:
    twin = MetaTwin()
    fb = FacebookPages(twin.client())
    check_profile(fb)
    await check_publish(fb, page())
    # Every publishing call went with the Page's own token, never the person's.
    for request in twin.requests:
        if request.method != "GET":
            assert PAGE_TOKEN in str(request.url)


async def test_facebook_photos_videos_and_reels() -> None:
    twin = MetaTwin()
    fb = FacebookPages(twin.client())
    one = await fb.execute(page(), post("post", PNG))
    assert one.status == "succeeded"
    assert one.platform_ref is not None
    assert one.platform_ref.startswith(f"{PAGE}_")
    assert (await fb.verify_execution(page(), post("post", PNG), one)).verified
    # Several photos: each uploaded unpublished, then one post carries them all.
    many = await fb.execute(page(), post("post", PNG, JPEG, key="pub-2"))
    assert many.platform_ref is not None
    assert len(twin.objects[many.platform_ref]["attached"]) == 2
    video = await fb.execute(page(), post("video", MP4, key="pub-3"))
    checked = await fb.verify_execution(page(), post("video", MP4), video)
    assert checked.verified
    assert checked.url == f"https://www.facebook.com/{PAGE}/videos/{video.platform_ref}/"
    reel = await fb.execute(page(), post("reel", MP4, key="pub-4"))
    assert reel.status == "succeeded"
    assert twin.objects[str(reel.platform_ref)]["kind"] == "reel"
    # Meta fetched each file from the link the engine gave, nothing else.
    assert twin.fetched == [PNG[1], PNG[1], JPEG[1], MP4[1], MP4[1]]
    # A lost answer is found by the post's text, so it is never sent twice.
    found = await fb.find_published(page(), post("reel", MP4, key="pub-4"))
    assert found is not None
    assert found.platform_ref == reel.platform_ref
    # Editing a video changes its description.
    edit = approved(
        "content.edit_published", platform_ref=video.platform_ref, copy={"text": "New words"}
    )
    edited = await fb.execute(page(), edit)
    assert (await fb.verify_execution(page(), edit, edited)).verified


async def test_facebook_refuses_what_it_cannot_send() -> None:
    fb = FacebookPages(MetaTwin().client())
    with pytest.raises(PermanentError, match="the text is empty"):
        await fb.execute(page(), post("post", text=""))
    with pytest.raises(PermanentError, match="takes photos"):
        await fb.execute(page(), post("post", MP4))
    with pytest.raises(PermanentError, match="exactly one video"):
        await fb.execute(page(), post("reel", JPEG))
    with pytest.raises(PermanentError, match="posted by a person"):
        await fb.execute(page(), post("story", JPEG))
    # A file the engine gave no link for is never sent.
    with pytest.raises(PermanentError, match="no links"):
        await fb.execute(page(), replace(post("post", JPEG), media_urls=()))
    with pytest.raises(PermanentError, match="https"):
        await fb.execute(page(), post("post", ("image/jpeg", "http://files.example.org/a.jpg")))
    # A post without text can't be told apart: a person looks before anything is resent.
    lost = await fb.find_published(page(), post("post", JPEG, text=""))
    assert lost is not None
    assert (lost.status, lost.error) == ("unknown", UNCHECKABLE)


async def test_facebook_lost_answers_and_refusals() -> None:
    twin = MetaTwin(lose_on="feed")
    fb = FacebookPages(twin.client())
    with pytest.raises(TransientError):
        await fb.execute(page(), post("post"))
    found = await fb.find_published(page(), post("post"))
    assert found is not None
    assert len(twin.live("post")) == 1
    twin.fail_next = (400, 4)
    with pytest.raises(RateLimitedError):
        await fb.execute(page(), post("post", key="pub-2"))
    twin.fail_next = (400, 200)
    with pytest.raises(AuthExpiredError, match="sign-in"):
        await fb.execute(page(), post("post", key="pub-3"))


async def test_facebook_delete_is_verified_by_reading() -> None:
    twin = MetaTwin()
    fb = FacebookPages(twin.client())
    made = await fb.execute(page(), post("post"))
    delete = approved("content.delete", platform_ref=made.platform_ref)
    gone = await fb.execute(page(), delete)
    assert (await fb.verify_execution(page(), delete, gone)).verified
    assert not (await fb.read_post(page(), str(made.platform_ref))).exists


# Instagram


async def test_instagram_passes_the_conformance_kit() -> None:
    twin = MetaTwin()
    ig = instagram(twin)
    check_profile(ig)
    await check_publish(ig, ig_account(), media=(JPEG,))
    for request in twin.requests:
        # A reply to a comment goes with the person's token, as its reference shows
        # ("A User access token from the user who created the comment"); posts with the Page's.
        if request.method != "GET" and not request.url.path.endswith("/replies"):
            assert PAGE_TOKEN in str(request.url)


async def test_instagram_waits_for_the_media_then_publishes_once() -> None:
    twin = MetaTwin(processing_checks=3)
    ig = instagram(twin)
    reel = await ig.execute(ig_account(), post("reel", MP4))
    assert reel.status == "succeeded"
    assert twin.objects[str(reel.platform_ref)]["media_product_type"] == "REELS"
    checks = [r for r in twin.requests if "status_code" in str(r.url)]
    assert len(checks) == 4
    carousel = await ig.execute(ig_account(), post("carousel", JPEG, MP4, key="pub-2"))
    assert carousel.status == "succeeded"
    story = await ig.execute(ig_account(), post("story", JPEG, key="pub-3"))
    assert twin.objects[str(story.platform_ref)].get("caption") is None
    assert twin.quota_usage == 3
    # A story has no caption to find it by: a person looks.
    lost = await ig.find_published(ig_account(), post("story", JPEG, key="pub-3"))
    assert lost is not None
    assert lost.status == "unknown"


async def test_instagram_never_publishes_what_meta_could_not_take_in() -> None:
    twin = MetaTwin(container_status="ERROR")
    ig = instagram(twin)
    with pytest.raises(PermanentError, match="could not take the media in"):
        await ig.execute(ig_account(), post("reel", MP4))
    # Still processing after the last check: nothing is published, the engine asks again.
    slow = MetaTwin(processing_checks=100)
    with pytest.raises(TransientError, match="still taking"):
        await instagram(slow).execute(ig_account(), post("reel", MP4))
    assert not slow.live()
    assert not twin.live()


async def test_instagram_refuses_what_it_cannot_send() -> None:
    ig = instagram(MetaTwin())
    with pytest.raises(PermanentError, match="JPEG"):
        await ig.execute(ig_account(), post("post", PNG))
    with pytest.raises(PermanentError, match="exactly one"):
        await ig.execute(ig_account(), post("post"))
    with pytest.raises(PermanentError, match="goes as a reel"):
        await ig.execute(ig_account(), post("post", MP4))
    with pytest.raises(PermanentError, match="2 to 10"):
        await ig.execute(ig_account(), post("carousel", JPEG))


async def test_instagram_waits_when_the_daily_posts_are_used() -> None:
    twin = MetaTwin(quota_usage=100)
    with pytest.raises(RateLimitedError):
        await instagram(twin).execute(ig_account(), post("post", JPEG))
    # Nothing was prepared: the limit is read before any container is made.
    assert not [r for r in twin.requests if r.method == "POST"]


async def test_instagram_lost_publish_answer_is_found_by_caption() -> None:
    twin = MetaTwin(lose_on="media_publish")
    ig = instagram(twin)
    with pytest.raises(TransientError):
        await ig.execute(ig_account(), post("post", JPEG))
    found = await ig.find_published(ig_account(), post("post", JPEG))
    assert found is not None
    assert (await ig.verify_execution(ig_account(), post("post", JPEG), found)).verified


def test_publishing_needs_the_publishing_permissions() -> None:
    fb, ig = FacebookPages().profile, Instagram().profile
    # Accounts signed in before (insights only) are posted by a person until they sign in
    # again and allow posting.
    mode, reason = mode_for(fb, "post", ("pages_show_list", "pages_read_engagement"))
    assert mode == "assisted"
    assert "pages_manage_posts" in reason
    assert mode_for(fb, "reel", fb.oauth_scopes) == ("api", "")
    old = ("instagram_basic", "instagram_manage_insights", "pages_show_list")
    assert mode_for(ig, "carousel", old)[0] == "assisted"
    assert mode_for(ig, "carousel", ig.oauth_scopes) == ("api", "")
    assert mode_for(fb, "story", fb.oauth_scopes)[0] == "assisted"


# Through the engine: the worker opens the sign-in and hands Meta links to the files.


class HttpsLinks:
    """The test store's links, as AWS S3 gives them (https), so Meta would take them."""

    def __init__(self, store: S3ObjectStore) -> None:
        self._store = store
        self.links: list[str] = []

    def __getattr__(self, name: str) -> object:
        return getattr(self._store, name)

    async def presign_download(
        self, key: str, filename: str, content_type: str, expires_seconds: int
    ) -> str:
        url = await self._store.presign_download(key, filename, content_type, expires_seconds)
        link = "https://" + url.split("://", 1)[1]
        self.links.append(link)
        return link


@pytest.fixture
async def meta_client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, settings=SETTINGS):
        yield c


@pytest.mark.integration
async def test_a_real_instagram_account_publishes_through_the_engine(
    meta_client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = await team(meta_client, test_db)
    adaptation = await approved_adaptation(t, test_db)
    made = await connect(t, "simulated_instagram", "ig-placeholder")
    ctx = OrgContext(UUID(t.org), "system", None)
    granted = Instagram().profile.oauth_scopes
    async with tenant_session(ctx, test_db.app_maker) as s:
        credential = await vault.store(
            s,
            ctx,
            build_sealer(SETTINGS),
            vault.OAuthTokens(SecretStr(USER_TOKEN), None, None, granted),
            brand_id=UUID(t.brand),
            provider="meta",
        )
        # The account as a Meta sign-in leaves it (the twin's row turned into a real one).
        row = await s.get(IntegrationAccount, UUID(made["id"]))
        assert row is not None
        row.platform, row.account_ref, row.data_realm = "instagram", IG, "live"
        row.credential_id = credential.id

    twin = MetaTwin()
    real = registry.get("instagram")
    assert isinstance(real, Instagram)
    monkeypatch.setattr(real, "_api", GraphApi("Instagram", twin.client()))
    monkeypatch.setattr(real, "_sleep", no_sleep)
    when = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    body = {
        "adaptation_id": adaptation["id"],
        "integration_account_id": made["id"],
        "scheduled_at": when,
        "idempotency_key": f"pub-{uuid4()}",
    }
    pub = await t.made("marketer", "POST", "/publications", body)
    assert (pub["mode"], pub["status"]) == ("api", "scheduled")

    store = HttpsLinks(s3_store)
    later = datetime.now(UTC) + timedelta(minutes=6)
    tokens = TokenConfig(SETTINGS.execution_token_key, 300)
    access = CredentialAccess(
        build_opener(SETTINGS),
        build_sealer(SETTINGS),
        twin.client(),
        oauth.configured_apps(SETTINGS),
    )
    done = await engine.attempt(
        test_db.app_maker,
        ctx,
        cast("ObjectStore", store),
        tokens,
        UUID(pub["id"]),
        now=later,
        credentials=access,
    )
    assert done.status == "published", done
    shown = await t.made("viewer", "GET", f"/publications/{pub['id']}", None)
    media = twin.live("ig")
    assert len(media) == 1
    assert shown["external_id"] == media[0]["id"]
    assert shown["url"] == f"https://www.instagram.com/p/{media[0]['id']}/"
    assert media[0]["caption"] == "Cool hills"
    # Meta fetched the picture from the short-lived link made for this send.
    assert twin.fetched == store.links
    assert len(store.links) == 1
