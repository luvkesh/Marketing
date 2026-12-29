"""The Instagram account insights connector (backlog 2.6.5).

Meta's answers follow the official shapes (Instagram API with Facebook Login: /me/accounts
with instagram_business_account, IG User insights; read 2026-12-13, links on the connector
profile). No test reaches Meta.
"""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from mos.connectors import oauth, registry
from mos.connectors.instagram import TRENDING_AUDIO, Instagram, parse, sounds
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
)
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import DataSource, MetricObservation
from mos.orchestration.activities import SyncActivities
from mos.orchestration.types import SyncRequest
from mos.vault.keys import build_opener, build_sealer
from tests.conftest import DbHandles
from tests.connector_conformance import check_profile, check_sync
from tests.helpers import auth, make_client
from tests.test_api_integrations import make_org
from tests.test_meta_pages import GRAPH, LONG, SETTINGS, SHORT, proof, take_proof

IG = "17841405822304914"
SCOPES = (
    "instagram_basic",
    "instagram_content_publish",
    "instagram_manage_contents",
    "instagram_manage_insights",
    "pages_show_list",
    "pages_read_engagement",
)
WINDOW = SyncWindow(date(2026, 11, 1), date(2026, 11, 3))


def unix(day: date) -> str:
    return str(int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()))


def series(*rows: tuple[str, Any], name: str = "reach", period: str = "day") -> dict[str, Any]:
    return {
        "data": [
            {
                "name": name,
                "period": period,
                "values": [{"value": v, "end_time": t} for t, v in rows],
                "title": "Accounts reached",
                "description": "",
                "id": f"{IG}/insights/{name}/{period}",
            }
        ],
        "paging": {
            "previous": f"{GRAPH}/{IG}/insights?access_token={LONG}&since=1",
            "next": f"{GRAPH}/{IG}/insights?access_token={LONG}&since=2",
        },
    }


# 1 November has a value, 2 November none (Meta leaves the day out), 3 November is 0. Values
# for days outside the window are ignored.
DEFAULT_INSIGHTS = series(
    ("2026-11-01T07:00:00+0000", 77),
    ("2026-11-02T07:00:00+0000", 410),
    ("2026-11-04T08:00:00+0000", 0),
    ("2026-11-05T08:00:00+0000", 12),
)


@dataclass
class Meta:
    """Meta's login, Graph and Instagram insights endpoints, as each test wants them."""

    insights: dict[str, Any] = field(default_factory=lambda: DEFAULT_INSIGHTS)
    audio: dict[str, Any] | None = None
    error: tuple[int, int] | None = None
    requests: list[httpx.Request] = field(default_factory=list)
    signed: list[tuple[str, bool]] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = request.url
        assert request.method == "GET"
        assert url.host == "graph.facebook.com"
        q = dict(url.params)
        path = url.path.removeprefix("/v26.0/")
        take_proof(q, self.signed, path)
        if path == "oauth/access_token":
            if q.get("grant_type") == "fb_exchange_token":
                return httpx.Response(
                    200, json={"access_token": LONG, "token_type": "bearer", "expires_in": 5183944}
                )
            return httpx.Response(
                200, json={"access_token": SHORT, "token_type": "bearer", "expires_in": 5400}
            )
        if path == "me/permissions":
            data = [{"permission": p, "status": "granted"} for p in (*SCOPES, "public_profile")]
            return httpx.Response(200, json={"data": data})
        if self.error is not None:
            status, code = self.error
            return httpx.Response(
                status,
                json={"error": {"message": f"bad {LONG}", "type": "OAuthException", "code": code}},
            )
        assert q["access_token"] == LONG
        if path == "me/accounts":
            if q.get("after") == "cursor-2":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "202020",
                                "name": "Blog",
                                "instagram_business_account": {"id": "17841400000000002"},
                            },
                            # The same account linked twice is offered once.
                            {
                                "id": "303030",
                                "name": "Old Page",
                                "instagram_business_account": {"id": IG, "username": "main"},
                            },
                        ],
                        "paging": {"cursors": {"before": "b", "after": "cursor-3"}},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "101010",
                            "name": "Main Page",
                            "instagram_business_account": {
                                "id": IG,
                                "username": "main",
                                "name": "Main",
                            },
                        },
                        {"id": "404040", "name": "No Instagram"},
                        {"id": "505050", "name": "Odd", "instagram_business_account": {"id": "x"}},
                    ],
                    "paging": {
                        "cursors": {"before": "a", "after": "cursor-2"},
                        "next": f"{GRAPH}/me/accounts?after=cursor-2",
                    },
                },
            )
        if path == IG:
            assert q == {"fields": "id", "access_token": LONG}
            return httpx.Response(200, json={"id": IG})
        if path == f"{IG}/insights":
            return httpx.Response(200, json=self.insights)
        if path == "ig_audio" and self.audio is not None:
            return httpx.Response(200, json=self.audio)
        return httpx.Response(404, json={"error": {"code": 803}})

    def insight_calls(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith("/insights")]


def account(token: str | None = LONG, ref: str = IG) -> Account:
    return Account(
        organization_id=uuid4(),
        brand_id=uuid4(),
        account_ref=ref,
        realm="live",
        access_token=SecretStr(token) if token else None,
    )


def instagram(meta: Meta) -> Instagram:
    return Instagram(httpx.AsyncClient(transport=httpx.MockTransport(meta.handler)))


def values(drafts: list[Any]) -> list[tuple[date, Any, str]]:
    return [(d.period_start, d.value, d.value_status) for d in drafts]


def test_profile_conforms() -> None:
    ig = registry.connectors()["instagram"]
    assert isinstance(ig, Instagram)
    check_profile(ig)
    assert (ig.profile.oauth_provider, ig.profile.oauth_scopes) == ("meta", SCOPES)
    assert (ig.profile.source_kind, ig.profile.channel) == ("meta_insights", "instagram")
    assert ig.profile.metrics == ("reach",)
    assert ig.profile.actions == (
        "content.publish",
        "content.delete",
        "community.reply",
        "community.message_reply",
    )
    assert ig.profile.oauth_optional_scopes == (
        "instagram_manage_comments",
        "instagram_manage_messages",
        "pages_manage_metadata",
    )
    assert ig.profile.fast_resources == ("post_comments", "messages")


async def test_lists_the_instagram_accounts_linked_to_the_pages() -> None:
    meta = Meta()
    choices = await instagram(meta).accounts(SecretStr(LONG))
    assert [(c.account_ref, c.display_name, c.detail) for c in choices] == [
        (IG, "@main", "Instagram account · linked to Main Page"),
        ("17841400000000002", "17841400000000002", "Instagram account · linked to Blog"),
    ]
    first, second = meta.requests
    assert dict(first.url.params)["fields"] == (
        "id,name,instagram_business_account{id,username,name}"
    )
    assert dict(second.url.params)["after"] == "cursor-2"


async def test_sync_reads_daily_reach_and_keeps_no_token() -> None:
    meta = Meta()
    ig = instagram(meta)
    result = await ig.sync(account(), "daily_account", WINDOW)
    check_sync(result, ig, WINDOW)

    (call,) = meta.insight_calls()
    assert dict(call.url.params) == {
        "metric": "reach",
        "period": "day",
        "metric_type": "time_series",
        "since": unix(date(2026, 11, 1)),
        "until": unix(date(2026, 11, 4)),
        "access_token": LONG,
    }
    text = result.raw.decode()
    assert LONG not in text
    raw = json.loads(text)
    assert "paging" not in raw["response"]
    assert raw["response"]["data"] == DEFAULT_INSIGHTS["data"]

    drafts = list(result.observations)
    assert drafts == parse(result.raw, "instagram")
    # A value whose end_time is 2 November is for 1 November; a day Meta leaves out has no
    # number.
    assert values(drafts) == [
        (date(2026, 11, 1), 410, "present"),
        (date(2026, 11, 2), None, "missing"),
        (date(2026, 11, 3), 0, "present"),
    ]
    assert {(d.metric_key, d.channel) for d in drafts} == {("reach", "instagram")}


async def test_every_call_is_signed() -> None:
    meta = Meta()
    prove = oauth.token_prover(oauth.META, oauth.configured_apps(SETTINGS)["meta"])
    ig = instagram(meta)
    signed = replace(account(), prove=prove)
    await ig.accounts(SecretStr(LONG), prove)
    assert (await ig.verify_connection(signed)).ok
    result = await ig.sync(signed, "daily_account", WINDOW)
    assert meta.signed == [
        ("me/accounts", True),
        ("me/accounts", True),
        (IG, True),
        (f"{IG}/insights", True),
    ]
    assert proof(LONG) not in result.raw.decode()


async def test_an_empty_answer_is_missing_not_zero() -> None:
    result = await instagram(Meta(insights={"data": []})).sync(account(), "daily_account", WINDOW)
    assert [v[2] for v in values(list(result.observations))] == ["missing"] * 3


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (series(("2026-11-02T07:00:00+0000", 1.5)), "whole count"),
        (series(("2026-11-02T07:00:00+0000", -1)), "whole count"),
        (series(("yesterday", 1)), "end_time"),
        (series(("2026-11-02T07:00:00+0000", 1), period="lifetime"), "daily values"),
        (
            {"data": [{"name": "reach", "period": "day", "total_value": {"value": 224}}]},
            "daily values",
        ),
    ],
)
async def test_unreadable_answers_are_refused(answer: dict[str, Any], message: str) -> None:
    with pytest.raises(PermanentError, match=message):
        await instagram(Meta(insights=answer)).sync(account(), "daily_account", WINDOW)


async def test_calls_that_cannot_be_made() -> None:
    ig = instagram(Meta())
    with pytest.raises(AuthExpiredError):
        await ig.sync(account(token=None), "daily_account", WINDOW)
    with pytest.raises(PermanentError, match="not an Instagram account id"):
        await ig.sync(account(ref="me"), "daily_account", WINDOW)
    with pytest.raises(PermanentError, match="at most 30 days"):
        await ig.sync(account(), "daily_account", SyncWindow(date(2026, 1, 1), date(2026, 1, 31)))
    with pytest.raises(PermanentError, match="unknown resource"):
        await ig.sync(account(), "daily_page", WINDOW)
    with pytest.raises(PermanentError, match="does not support"):
        await ig.execute(account(), ApprovedAction(uuid4(), "content.edit_published", {}, "h", "k"))


@pytest.mark.parametrize(
    ("code", "error"),
    [(190, AuthExpiredError), (10, AuthExpiredError), (80002, RateLimitedError)],
)
async def test_meta_errors(code: int, error: type[Exception]) -> None:
    with pytest.raises(error) as raised:
        await instagram(Meta(error=(400, code))).sync(account(), "daily_account", WINDOW)
    assert LONG not in str(raised.value)
    assert "bad" not in str(raised.value)


async def test_checking_access() -> None:
    assert (await instagram(Meta()).verify_connection(account())).ok
    assert not (await instagram(Meta(error=(400, 190))).verify_connection(account())).ok

    def other(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "17841400000000009"})

    ig = Instagram(httpx.AsyncClient(transport=httpx.MockTransport(other)))
    health = await ig.verify_connection(account())
    assert (health.ok, health.detail) == (False, "Meta answered for another account")


# --- signing in and syncing through the worker -------------------------------------------------


@pytest.fixture
def meta(monkeypatch: pytest.MonkeyPatch) -> Meta:
    fake = Meta()
    monkeypatch.setitem(registry.connectors(), "instagram", instagram(fake))
    return fake


@pytest.fixture
def http(meta: Meta) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(meta.handler))


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, http: httpx.AsyncClient
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, settings=SETTINGS, oauth_http=http):
        yield c


@pytest.mark.integration
async def test_an_account_is_connected_with_a_meta_sign_in_and_synced_by_the_worker(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    meta: Meta,
    http: httpx.AsyncClient,
) -> None:
    org = await make_org(client)
    base = f"{org.base}/brands/{org.brand_id}/integrations/sign-ins"
    started = await client.post(base, json={"platform": "instagram"}, headers=auth(org.owner))
    assert started.status_code == 201, started.text
    query = parse_qs(urlsplit(started.json()["authorization_url"]).query)
    # Comments are asked for too, but a sign-in without them still connects.
    assert query["scope"] == [
        " ".join(
            (
                *SCOPES,
                "instagram_manage_comments",
                "instagram_manage_messages",
                "pages_manage_metadata",
            )
        )
    ]
    sign_in = started.json()["sign_in"]["id"]
    done = await client.post(
        f"{base}/{sign_in}/complete",
        json={"state": query["state"][0], "code": "AQ-code"},
        headers=auth(org.owner),
    )
    assert done.status_code == 200, done.text
    assert [a["account_ref"] for a in done.json()["accounts"]] == [IG, "17841400000000002"]
    connected = await client.post(
        f"{base}/{sign_in}/connect", json={"account_ref": IG}, headers=auth(org.owner)
    )
    assert connected.status_code == 201, connected.text
    assert (connected.json()["platform"], connected.json()["channel"]) == (
        "instagram",
        "instagram",
    )
    account_id = UUID(connected.json()["id"])

    access = CredentialAccess(
        build_opener(SETTINGS), build_sealer(SETTINGS), http, oauth.configured_apps(SETTINGS)
    )
    worker = SyncActivities(
        maker=test_db.app_maker, store=s3_store, limiter=None, credentials=access
    )
    report = await worker.sync(
        SyncRequest(
            org_id=org.org_id,
            brand_id=org.brand_id,
            account_id=account_id,
            resource="daily_account",
            window_start=WINDOW.start,
            window_end=WINDOW.end,
        )
    )
    assert (report.created, report.written) == (True, 3)
    # Every Graph call made with a token, at sign-in and in the worker, was signed.
    assert {path for path, _ in meta.signed} == {
        "me",
        "me/permissions",
        "me/accounts",
        f"{IG}/insights",
    }
    assert all(ok for _, ok in meta.signed)

    ctx = OrgContext(org.org_id, "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, account_id)
        assert row is not None
        source = await s.get(DataSource, row.data_source_id)
        assert source is not None
        assert (source.kind, source.channel, source.data_realm, source.settlement_days) == (
            "meta_insights",
            "instagram",
            "live",
            3,
        )
        reach = list(
            await s.scalars(
                select(MetricObservation)
                .where(MetricObservation.data_source_id == source.id)
                .order_by(MetricObservation.period_start)
            )
        )
        assert [(None if o.value is None else int(o.value)) for o in reach] == [410, None, 0]

    # Before the sounds are read the video maker says so; then it lists them.
    sounds_url = f"{org.base}/brands/{org.brand_id}/video-maker/sounds"
    before = (await client.get(sounds_url, headers=auth(org.owner))).json()
    assert (before["sounds"], before["reason"]) == (
        [],
        "The trending sounds are read with the Instagram account's next sync.",
    )
    meta.audio = AUDIO
    report = await worker.sync(
        SyncRequest(
            org_id=org.org_id,
            brand_id=org.brand_id,
            account_id=account_id,
            resource=TRENDING_AUDIO,
            window_start=WINDOW.start,
            window_end=WINDOW.end,
        )
    )
    assert (report.created, report.written) == (True, 0)
    listed = (await client.get(sounds_url, headers=auth(org.owner))).json()
    assert [x["title"] for x in listed["sounds"]] == ["Monsoon Nights", "Quiet Piano"]
    assert listed["reason"] is None
    assert listed["account"] == "@main"
    # Another business sees none of them.
    other = await make_org(client)
    theirs = (
        await client.get(
            f"{other.base}/brands/{other.brand_id}/video-maker/sounds", headers=auth(other.owner)
        )
    ).json()
    assert theirs["sounds"] == []
    assert theirs["reason"].startswith("Connect the brand's Instagram")


# The Audio API's answer (developers.facebook.com/docs/instagram-platform/content-publishing/
# audio-api, read 2026-12-22): no search words, so what is trending.
AUDIO = {
    "audio": [
        {
            "audio_id": "1234567890",
            "title": "Monsoon Nights",
            "display_artist": "Arijit Example",
            "duration_in_ms": 31500,
            "cover_artwork_thumbnail_uri": "https://scontent.cdninstagram.com/cover.jpg",
            "download_url": "https://scontent.cdninstagram.com/song.m4a?oh=signed",
            "on_platform_audio_preview_link": "https://www.instagram.com/reels/audio/1234567890/",
            "is_ads_eligible": True,
            "ig_username": "arijit",
            "audio_type": "music",
        },
        {"audio_id": "1234567890", "title": "The same one again"},
        {"audio_id": "x1", "title": "Not an id"},
        {"audio_id": "222", "title": "  Quiet Piano ", "cover_artwork_thumbnail_uri": "http://x"},
    ]
}


async def test_trending_sounds_are_kept_without_their_download_links() -> None:
    meta = Meta(audio=AUDIO)
    result = await instagram(meta).sync(account(), TRENDING_AUDIO, WINDOW)
    assert result.observations == ()
    (call,) = [r for r in meta.requests if r.url.path.endswith("/ig_audio")]
    assert dict(call.url.params) == {
        "audio_type": "music",
        "user_id": IG,
        "access_token": LONG,
    }
    text = result.raw.decode()
    assert LONG not in text
    assert "download_url" not in text
    assert "song.m4a" not in text
    refused, found = sounds(result.raw)
    assert refused is None
    assert [(x.audio_id, x.title, x.artist, x.seconds) for x in found] == [
        ("1234567890", "Monsoon Nights", "Arijit Example", 31.5),
        ("222", "Quiet Piano", None, None),
    ]
    assert found[0].ads_eligible
    assert not found[1].ads_eligible
    assert found[0].preview == "https://www.instagram.com/reels/audio/1234567890/"
    assert found[1].cover is None  # only https links are shown


async def test_a_refused_sound_list_keeps_the_account_syncing() -> None:
    # No permission yet (code 10): kept as unavailable, not an expired sign-in.
    result = await instagram(Meta(error=(400, 10))).sync(account(), TRENDING_AUDIO, WINDOW)
    refused, found = sounds(result.raw)
    assert found == []
    assert refused is not None
    assert "code 10" in refused
    assert LONG not in result.raw.decode()
    assert "bad" not in refused
