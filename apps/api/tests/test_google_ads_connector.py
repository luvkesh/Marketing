"""The Google Ads sign-in connector against recorded answers in Google's documented shapes
(REST auth and examples pages, CustomerService and Customer protos, read 2026-12-21): it
lists the ad accounts a sign-in reaches, leaves out manager accounts, reads daily campaign
spend, and cannot be connected until the deployment switches it on (its Cloud project has
production access; developer tokens were sunset). No test reaches Google."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from mos.connectors import ads, registry
from mos.connectors.google_ads.connector import ACCESSIBLE, GoogleAdsConnector
from mos.connectors.sdk import (
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
    TransientError,
    deployment_ready,
)
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.connector_conformance import check_profile, check_sync, demo_account
from tests.helpers import auth, make_client
from tests.test_api_integrations import make_org
from tests.test_sign_in import SETTINGS

ACCESS = "ya29.google-ads-test-access"
WINDOW = SyncWindow(date(2026, 12, 1), date(2026, 12, 2))
CUSTOMERS: dict[str, dict[str, Any]] = {
    "1234567890": {
        "id": "1234567890",
        "descriptiveName": "Aertrip Search",
        "currencyCode": "INR",
        "timeZone": "Asia/Kolkata",
        "status": "ENABLED",
        "manager": False,
    },
    "9990001111": {
        "id": "9990001111",
        "descriptiveName": "Agency manager",
        "currencyCode": "INR",
        "timeZone": "Asia/Kolkata",
        "status": "ENABLED",
        "manager": True,
    },
}
CAMPAIGN = "customers/1234567890/campaigns/20000000001"


def _stream(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"results": results, "fieldMask": "customer.id", "requestId": "twin"}]


def _failure(status: int, grpc: str, code: dict[str, str]) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "error": {
                "code": status,
                "status": grpc,
                "details": [{"errors": [{"errorCode": code}]}],
            }
        },
    )


class GoogleAdsTwin:
    """Answers listAccessibleCustomers and googleAds:searchStream as the docs show."""

    def __init__(self, fail: Callable[[httpx.Request], httpx.Response | None] | None = None):
        self.requests: list[httpx.Request] = []
        self.fail = fail
        self.customers = dict(CUSTOMERS)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail is not None and (failed := self.fail(request)) is not None:
            return failed
        if request.headers.get("authorization") != f"Bearer {ACCESS}":
            return _failure(401, "UNAUTHENTICATED", {"authenticationError": "OAUTH_TOKEN_INVALID"})
        if str(request.url) == ACCESSIBLE and request.method == "GET":
            names = [f"customers/{c}" for c in self.customers]
            return httpx.Response(200, json={"resourceNames": names})
        path = request.url.path
        if request.method == "POST" and path.endswith("/googleAds:searchStream"):
            customer = path.split("/")[3]
            if customer not in self.customers:
                return _failure(
                    403, "PERMISSION_DENIED", {"authorizationError": "USER_PERMISSION_DENIED"}
                )
            query = json.loads(request.content)["query"]
            if "FROM customer" in query:
                return httpx.Response(200, json=_stream([{"customer": self.customers[customer]}]))
            rows = [
                {
                    "campaign": {"resourceName": CAMPAIGN},
                    "segments": {"date": day},
                    "metrics": {"costMicros": micros, "impressions": "1200", "clicks": "40"},
                }
                for day, micros in (("2026-12-01", "1500000000"), ("2026-12-02", "250500000"))
            ]
            return httpx.Response(200, json=_stream(rows))
        return httpx.Response(404, json={"error": {"code": 404, "status": "NOT_FOUND"}})

    def connector(self, enabled: bool = True) -> GoogleAdsConnector:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return GoogleAdsConnector(http, enabled=lambda: enabled)


def account(ref: str = "1234567890") -> Any:
    return replace(demo_account(ref), access_token=SecretStr(ACCESS))


async def test_google_ads_passes_the_conformance_kit_and_reads_spend() -> None:
    c = GoogleAdsTwin().connector()
    check_profile(c)
    result = await c.sync(account(), ads.SPEND, WINDOW)
    check_sync(result, c, WINDOW)
    spend = [
        (o.period_start, o.value, o.currency)
        for o in result.observations
        if o.metric_key == "spend"
    ]
    # 1,500 rupees and 250.50 rupees, in paise.
    assert spend == [(date(2026, 12, 1), 150_000, "INR"), (date(2026, 12, 2), 25_050, "INR")]
    assert {o.entity_id for o in result.observations} == {CAMPAIGN}
    assert {o.metric_key for o in result.observations} == {"spend", "impressions", "clicks"}
    assert (await c.verify_connection(account())).ok


async def test_the_sign_in_lists_ad_accounts_without_managers() -> None:
    twin = GoogleAdsTwin()
    choices = await twin.connector().accounts(SecretStr(ACCESS))
    assert [(c.account_ref, c.display_name) for c in choices] == [("1234567890", "Aertrip Search")]
    assert choices[0].detail == "Account 123-456-7890 · INR"
    # No developer token (sunset) and no manager's login-customer-id.
    assert not any("developer-token" in r.headers for r in twin.requests)
    assert not any("login-customer-id" in r.headers for r in twin.requests)


async def test_an_unreadable_account_is_left_out_of_the_list() -> None:
    twin = GoogleAdsTwin()
    twin.customers["5550001111"] = {}

    def refuse(request: httpx.Request) -> httpx.Response | None:
        if "/customers/5550001111/" in request.url.path:
            return _failure(
                403, "PERMISSION_DENIED", {"authorizationError": "CUSTOMER_NOT_ENABLED"}
            )
        return None

    twin.fail = refuse
    choices = await twin.connector().accounts(SecretStr(ACCESS))
    assert [c.account_ref for c in choices] == ["1234567890"]


async def test_errors_map_to_connector_errors_without_secrets() -> None:
    expired = GoogleAdsTwin(
        lambda r: _failure(401, "UNAUTHENTICATED", {"authenticationError": "OAUTH_TOKEN_EXPIRED"})
    )
    with pytest.raises(AuthExpiredError):
        await expired.connector().accounts(SecretStr(ACCESS))
    quota = GoogleAdsTwin(
        lambda r: _failure(429, "RESOURCE_EXHAUSTED", {"quotaError": "RESOURCE_EXHAUSTED"})
    )
    with pytest.raises(RateLimitedError):
        await quota.connector().sync(account(), ads.SPEND, WINDOW)

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    down = GoogleAdsConnector(
        httpx.AsyncClient(transport=httpx.MockTransport(offline)),
        enabled=lambda: True,
    )
    with pytest.raises(TransientError) as caught:
        await down.sync(account(), ads.SPEND, WINDOW)
    assert caught.value.__cause__ is None
    assert ACCESS not in str(caught.value)
    with pytest.raises(PermanentError):
        await GoogleAdsTwin().connector().sync(account("not-an-id"), ads.SPEND, WINDOW)


async def test_until_switched_on_it_is_not_ready_and_calls_nothing() -> None:
    twin = GoogleAdsTwin()
    c = twin.connector(enabled=False)
    assert not c.ready
    assert not deployment_ready(c)
    assert deployment_ready(twin.connector())
    with pytest.raises(PermanentError):
        await c.accounts(SecretStr(ACCESS))
    assert twin.requests == []
    # Connectors without the property are always ready.
    assert deployment_ready(registry.get("ga4"))


@pytest.mark.integration
async def test_google_ads_is_listed_but_not_connectable_until_switched_on(
    test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    assert not deployment_ready(registry.get("google_ads"))  # off by default
    async for client in make_client(test_db, store=s3_store, settings=SETTINGS):
        org = await make_org(client)
        listed = (await client.get(f"{org.base}/connectors", headers=auth(org.owner))).json()
        google_ads = next(c for c in listed if c["platform"] == "google_ads")
        assert (google_ads["sign_in"], google_ads["connectable"]) == ("google", False)
        ga4 = next(c for c in listed if c["platform"] == "ga4")
        assert ga4["connectable"] is True
        r = await client.post(
            f"{org.base}/brands/{org.brand_id}/integrations/sign-ins",
            json={"platform": "google_ads"},
            headers=auth(org.owner),
        )
        assert (r.status_code, r.json()["code"]) == (422, "sign_in_not_configured")
