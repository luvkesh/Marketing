"""Google Ads with a person's Google sign-in (backlog 7.2.3, part 1): connect an ad account
and read its spend.

Read-only. ``accounts`` lists the Google Ads accounts the sign-in reaches directly
(``customers:listAccessibleCustomers``), manager accounts left out because they run no
campaigns; ``sync`` reads the account's currency, then each campaign's cost, impressions
and clicks per day (``googleAds:searchStream``), with the readers the simulated twin
answers (``parse``). Launching and changing campaigns stays on the twin until the live
mutate calls are built.

Google Ads API access belongs to the Google Cloud project of the deployment's Google sign-in
client (developer tokens were sunset on 2026-09-09; access levels Test, Explorer, Basic and
Standard are granted to the project). A project with only Test access is refused on real ad
accounts, so the platform stays off until ``Settings.google_ads_enabled`` says the project has
Explorer access or more: until then the sign-in is refused and the Connected accounts page
says it is not set up. The business signs in as a user of its own ad account, so no
``login-customer-id`` is sent. Docs are on the profile and in README.md.
"""

import json
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any, Final

import httpx
from pydantic import SecretStr

from mos.connectors import ads
from mos.connectors.google_ads import parse
from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    AccountChoice,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ConnectorError,
    ExecutionResult,
    Health,
    ObservationDraft,
    PermanentError,
    SyncResult,
    SyncWindow,
    TokenProver,
    TransientError,
    Verification,
)
from mos.core.config import get_settings

PLATFORM: Final = "google_ads"
SCOPE: Final = "https://www.googleapis.com/auth/adwords"
BASE: Final = f"https://googleads.googleapis.com/{parse.VERSION}"
ACCESSIBLE: Final = f"{BASE}/customers:listAccessibleCustomers"
SEARCH: Final = BASE + "/customers/{customer}/googleAds:searchStream"
# The accounts list names each account with this query (``manager`` leaves out manager
# accounts, which hold no campaigns of their own).
ACCOUNT_QUERY: Final = (
    "SELECT customer.id, customer.descriptive_name, customer.currency_code, "
    "customer.time_zone, customer.status, customer.manager FROM customer"
)
MAX_ACCOUNTS: Final = 50
DOCS: Final = (
    "https://developers.google.com/google-ads/api/docs/api-policy/developer-token",
    "https://developers.google.com/google-ads/api/rest/auth",
    "https://developers.google.com/google-ads/api/rest/examples",
    "https://developers.google.com/google-ads/api/rest/common/search",
    "https://developers.google.com/google-ads/api/rest/design/json-mappings",
    "https://developers.google.com/google-ads/api/docs/best-practices/understand-api-errors",
    "https://github.com/googleapis/googleapis/blob/master/google/ads/googleads/v26/services/customer_service.proto",
    "https://github.com/googleapis/googleapis/blob/master/google/ads/googleads/v26/resources/customer.proto",
)


def _deployment_enabled() -> bool:
    return get_settings().google_ads_enabled


class GoogleAdsConnector:
    profile = CapabilityProfile(
        platform=PLATFORM,
        version="1",
        channel="google_ads",
        simulated=False,
        sync_resources=(ads.SPEND,),
        metrics=("spend", "impressions", "clicks"),
        actions=(),
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 21),
        rate_limit=BucketSpec(capacity=10, refill_per_second=0.2),
        # Not stated on the pages read (README.md): the last three days are read again, as
        # the twin restates them.
        settlement_days=3,
        oauth_provider="google",
        oauth_scopes=(SCOPE,),
    )

    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        enabled: Callable[[], bool] = _deployment_enabled,
    ) -> None:
        self._http = http
        self._enabled = enabled

    @property
    def ready(self) -> bool:
        """The deployment's Cloud project has production access; until then nothing can be
        connected."""
        return self._enabled()

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=30.0, follow_redirects=False)
        return self._http

    def _headers(self, token: SecretStr) -> dict[str, str]:
        if not self.ready:
            raise PermanentError("Google Ads is not switched on for this deployment yet")
        return {"Authorization": f"Bearer {token.get_secret_value()}", "Accept": "application/json"}

    async def _call(
        self, method: str, url: str, token: SecretStr, body: Mapping[str, Any] | None = None
    ) -> bytes:
        headers = self._headers(token)
        try:
            response = await self.http.request(method, url, headers=headers, json=body)
        except httpx.HTTPError:
            # Never chained: the request holds the access token.
            raise TransientError("Google Ads could not be reached") from None
        if response.status_code != 200:
            raise parse.error(response.content, response.status_code)
        return response.content

    async def _search(self, customer: str, token: SecretStr, query: str) -> bytes:
        if not customer.isdigit():
            raise PermanentError(f"not a Google Ads account id: {customer!r}")
        return await self._call("POST", SEARCH.format(customer=customer), token, {"query": query})

    async def accounts(
        self, access_token: SecretStr, prove: TokenProver | None = None
    ) -> tuple[AccountChoice, ...]:
        listed = json.loads(await self._call("GET", ACCESSIBLE, access_token))
        names = [str(n) for n in listed.get("resourceNames", [])][:MAX_ACCOUNTS]
        choices: list[AccountChoice] = []
        for name in names:
            customer = name.removeprefix("customers/")
            try:
                raw = await self._search(customer, access_token, ACCOUNT_QUERY)
                found = next(parse.rows(raw), None)
                read = parse.customer(raw)
            except AuthExpiredError:
                raise
            except ConnectorError:
                # A cancelled or unreadable account is left out, not the whole list.
                continue
            if found is not None and (found.get("customer") or {}).get("manager") is True:
                continue
            choices.append(
                AccountChoice(
                    read.account_ref,
                    read.name[:200],
                    f"Account {_dashed(read.account_ref)} · {read.currency}"[:200],
                )
            )
        return tuple(choices)

    def _token(self, account: Account) -> SecretStr:
        if account.access_token is None:
            raise AuthExpiredError("no Google sign-in was given for this call")
        return account.access_token

    async def verify_connection(self, account: Account) -> Health:
        try:
            raw = await self._search(account.account_ref, self._token(account), ACCOUNT_QUERY)
            read = parse.customer(raw)
        except ConnectorError as exc:
            return Health(False, str(exc)[:300])
        if read.status != "active":
            return Health(False, f"the Google Ads account is not active ({read.detail})")
        return Health(True, "Google Ads answered for this account")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        if resource != ads.SPEND:
            raise PermanentError(f"unknown resource {resource!r}")
        token = self._token(account)
        customer_raw = await self._search(account.account_ref, token, parse.CUSTOMER_QUERY)
        currency = parse.customer(customer_raw).currency
        query = parse.SPEND_QUERY.format(start=window.start.isoformat(), end=window.end.isoformat())
        spend_raw = await self._search(account.account_ref, token, query)
        drafts: list[ObservationDraft] = []
        for d in parse.spend(spend_raw, currency):
            common: dict[str, Any] = {
                "period_start": d.day,
                "period_end": d.day,
                "grain": "day",
                "channel": self.profile.channel,
                "entity_type": "ad_campaign",
                "entity_id": d.campaign_ref,
            }
            drafts.append(
                ObservationDraft("spend", value=d.spend_minor, currency=currency, **common)
            )
            for key, value in (("impressions", d.impressions), ("clicks", d.clicks)):
                if value is not None:
                    drafts.append(ObservationDraft(key, value=value, **common))
        raw = json.dumps(
            {
                "customer": json.loads(customer_raw),
                "spend": json.loads(spend_raw),
                "query": query,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return SyncResult(raw, "application/json", tuple(drafts))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("Google Ads campaigns are not changed from here yet")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, "Google Ads campaigns are not changed from here yet")


def _dashed(customer_id: str) -> str:
    """1234567890 → 123-456-7890, as Google Ads shows account ids."""
    if len(customer_id) != 10:
        return customer_id
    return f"{customer_id[:3]}-{customer_id[3:6]}-{customer_id[6:]}"
