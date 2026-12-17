"""Connector template (backlog 9.7.1): the starting point for a new platform.

Copy it with ``python -m mos.cli connector-new <platform>`` and follow
docs/CONNECTOR_SDK.md. It is a complete read-only connector for an imaginary analytics API
whose answers are made up by its twin (``twin.py``), so it passes the conformance kit as it
stands. It is never registered (``mos.connectors.registry``): there is no such platform.

What a real connector changes, in order:

1. Read the platform's official documentation first and list every page used in ``DOCS``
   with the day it was read (``docs_reviewed_on``) and in README.md (CLAUDE.md rule 14).
   Never invent an endpoint, a field or a limit.
2. Set ``simulated=False``; the kit then requires the documentation links.
3. Replace ``BASE_URL``, the request and ``parse`` with the documented ones, and the twin's
   answers with the documented response shapes.
4. Set ``rate_limit``, ``freshness_sla_hours``, ``settlement_days`` from the documented
   limits and data delays, and ``oauth_provider``/``oauth_scopes`` if a person signs in.
5. Add actions only through the Action Gateway: list them in ``actions`` (each must be in
   ``mos.governance.catalog``) and implement ``execute`` and ``verify_execution``; nothing
   but the connector worker ever calls ``execute``.
"""

import json
from datetime import date
from decimal import Decimal

import httpx
from pydantic import SecretStr

from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    Health,
    ObservationDraft,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    TransientError,
    Verification,
)

PLATFORM = "template"
PRODUCT = "Template Analytics"
# A reserved name (RFC 2606): nothing answers here, only the twin.
BASE_URL = "https://api.template.invalid/v1"
# Official documentation pages the connector was built from (none: the platform is made up).
DOCS: tuple[str, ...] = ()
DAILY = "daily_traffic"
MAX_WINDOW_DAYS = 90
RETRY_SECONDS = 30.0


def raise_for(response: httpx.Response, what: str) -> None:
    """Map the platform's answer to the contract's errors: the worker retries transient and
    rate-limited calls, marks the account expired on an auth error, and stops on the rest."""
    status = response.status_code
    if status == 200:
        return
    if status == 401:
        raise AuthExpiredError(f"{PRODUCT} no longer accepts this sign-in ({what})")
    if status == 429:
        retry = response.headers.get("Retry-After", "")
        raise RateLimitedError(float(retry) if retry.isdigit() else RETRY_SECONDS)
    if status >= 500:
        raise TransientError(f"{PRODUCT} is unavailable ({what}: {status})")
    raise PermanentError(f"{PRODUCT} refused the request ({what}: {status})")


class TemplateConnector:
    profile = CapabilityProfile(
        platform=PLATFORM,
        version="1",
        channel="website",
        # A real platform: False, with ``docs`` and ``docs_reviewed_on`` set.
        simulated=True,
        sync_resources=(DAILY,),
        # Each must be a KPI registry input (mos.measurement registry units).
        metrics=("sessions",),
        actions=(),
        docs=DOCS,
        docs_reviewed_on=None,
        # From the platform's documented quota, shared by every worker per account.
        rate_limit=BucketSpec(capacity=10, refill_per_second=0.5),
        freshness_sla_hours=36,
        sync_interval_hours=6,
        settlement_days=1,
    )

    def __init__(self, http: httpx.AsyncClient | None = None, base_url: str = BASE_URL) -> None:
        self._http = http or httpx.AsyncClient(timeout=20.0, follow_redirects=False)
        self._base = base_url.rstrip("/")

    def _headers(self, account: Account) -> dict[str, str]:
        token: SecretStr | None = account.access_token
        if token is None:
            raise AuthExpiredError(f"no {PRODUCT} sign-in was given for this call")
        return {"Authorization": f"Bearer {token.get_secret_value()}"}

    async def _get(self, account: Account, path: str, params: dict[str, str], what: str) -> bytes:
        try:
            response = await self._http.get(
                f"{self._base}{path}", params=params, headers=self._headers(account)
            )
        except httpx.TransportError as exc:
            raise TransientError(f"{PRODUCT} could not be reached ({what})") from exc
        raise_for(response, what)
        return response.content

    async def verify_connection(self, account: Account) -> Health:
        try:
            await self._get(account, f"/accounts/{account.account_ref}", {}, "check access")
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        return Health(True, f"{PRODUCT} answered for this account")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        if resource not in self.profile.sync_resources:
            raise PermanentError(f"unknown resource {resource!r}")
        if window.days > MAX_WINDOW_DAYS:
            raise PermanentError(f"at most {MAX_WINDOW_DAYS} days per sync")
        raw = await self._get(
            account,
            f"/accounts/{account.account_ref}/daily",
            {"start": window.start.isoformat(), "end": window.end.isoformat()},
            "daily sessions",
        )
        # The answer is stored unchanged; every number is parsed from it.
        return SyncResult(raw, "application/json", parse(raw, window, self.profile.channel))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError(f"{PRODUCT} is read-only here")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, f"{PRODUCT} is read-only here")


def parse(raw: bytes, window: SyncWindow, channel: str) -> tuple[ObservationDraft, ...]:
    """One observation per day the platform answered for. A day it marks as not yet
    processed is ``missing``, never zero (CLAUDE.md rule 6); a day it leaves out gives no
    observation at all, so measurement reports it as unavailable."""
    try:
        body = json.loads(raw)
        rows = body["days"]
    except (ValueError, KeyError, TypeError) as exc:
        raise PermanentError(f"{PRODUCT} answered in an unknown shape") from exc
    drafts: list[ObservationDraft] = []
    for row in rows:
        try:
            day = date.fromisoformat(str(row["date"]))
        except (KeyError, ValueError, TypeError) as exc:
            raise PermanentError(f"{PRODUCT} answered a row without a date") from exc
        if not window.start <= day <= window.end:
            continue
        sessions = row.get("sessions")
        if sessions is None:
            drafts.append(
                ObservationDraft("sessions", day, day, "day", None, "missing", channel=channel)
            )
            continue
        value = Decimal(str(sessions))
        if value != value.to_integral_value() or value < 0:
            raise PermanentError(f"{PRODUCT} answered a session count that is not a count")
        drafts.append(ObservationDraft("sessions", day, day, "day", int(value), channel=channel))
    return tuple(drafts)
