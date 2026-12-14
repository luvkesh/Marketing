"""The connector contract (INTEGRATION_MATRIX.md §2), v1 subset.

v1 covers what measurement and execution need: capabilities, health, sync, execute and
verify, plus, for platforms reached with a person's sign-in, the accounts a sign-in can
reach (``SignInConnector``; the OAuth flow itself is in ``mos.connectors.oauth``).
Webhooks and reconciliation are added with the first platform connector that needs them.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import SecretStr

from mos.connectors.ratelimit import BucketSpec

Realm = Literal["live", "demo", "test"]
ValueStatus = Literal["present", "missing", "withheld"]
Grain = Literal["day", "week", "month", "quarter", "year", "lifetime"]
DEFAULT_RATE_LIMIT = BucketSpec(capacity=60, refill_per_second=1.0)


PublishMode = Literal["api", "assisted"]


@dataclass(frozen=True)
class PublishFormat:
    """One calendar format (``mos.planning.calendar.CHANNEL_FORMATS``) and how it is
    published: by API, or by a person (assisted) for the reason given."""

    format: str
    mode: PublishMode
    reason: str = ""


@dataclass(frozen=True)
class Publishing:
    """What a connector publishes (backlog 5.1.1).

    Posts always go out on our own schedule through the Action Gateway: a platform's own
    scheduling is never used, so a pause or a QA failure on the day still stops a post.
    """

    formats: tuple[PublishFormat, ...]
    # Scopes the account's sign-in must have granted to publish by API.
    scopes: tuple[str, ...] = ()
    # The platform offers its own scheduling (shown for reference; not used).
    platform_scheduling: bool = False
    edits: bool = False
    deletes: bool = False
    # The platform read that confirms a post exists ("published means verified").
    verified_by: str = ""
    # Documented cap on posts per account in a moving 24 hours, and on uploads per day for
    # the whole API project (YouTube).
    daily_cap: int | None = None
    project_daily_cap: int | None = None
    # Documented price per post for pay-per-use APIs, in USD nanos (as model costs are).
    post_cost_nanos: int | None = None
    post_with_link_cost_nanos: int | None = None

    def format(self, key: str) -> PublishFormat | None:
        return next((f for f in self.formats if f.format == key), None)


@dataclass(frozen=True)
class CapabilityProfile:
    platform: str
    version: str
    # Channel key used by measurement and the gateway (e.g. "instagram").
    channel: str
    simulated: bool
    sync_resources: tuple[str, ...]
    # Metric keys it reports; each must be a KPI registry input.
    metrics: tuple[str, ...]
    # Action types it can execute; each must be in the gateway catalogue.
    actions: tuple[str, ...]
    # Markets (ISO 3166-1 alpha-2) where the platform is not available.
    unavailable_markets: tuple[str, ...] = ()
    # Official documentation the connector was built from, and when it was read.
    docs: tuple[str, ...] = ()
    docs_reviewed_on: date | None = None
    # Calls per account, shared by all workers (set from the platform's documented limits).
    rate_limit: BucketSpec = DEFAULT_RATE_LIMIT
    # How long its numbers stay current without a sync: the freshness SLA of the source a
    # connected account fills (KPI_REGISTRY.md §3.9).
    freshness_sla_hours: int = 36
    # How often its accounts are synced (AccountSync workflow); well inside the SLA.
    sync_interval_hours: int = 6
    # Days the platform may still change after the day ends: scheduled syncs read them
    # again, and the source a connected account fills settles after them.
    settlement_days: int = 0
    # Platforms reached with a person's sign-in: the provider (mos.connectors.oauth) and
    # the scopes it must grant. None for simulated platforms.
    oauth_provider: str | None = None
    oauth_scopes: tuple[str, ...] = ()
    # The measurement source kind its accounts fill (data_source.kind), when it is not the
    # platform key: several Meta platforms fill "meta_insights" sources.
    source_kind: str | None = None
    # What it publishes, and how (backlog 5.1.1); None for read-only connectors.
    publishing: Publishing | None = None


# Makes the proof a provider wants with each call made with an access token (Meta's
# ``appsecret_proof``, an HMAC of the token keyed with the app secret), so a connector can
# sign its calls, including with tokens it reads during the call (a Page's own token),
# without ever holding the app secret.
TokenProver = Callable[[SecretStr], SecretStr]


@dataclass(frozen=True)
class Account:
    """The account a call is for. It carries at most a short-lived access token, which the
    connector worker opens from the vault for this one call; never a refresh token, and
    connectors cannot reach the vault themselves. ``prove`` is set when the provider wants
    each call signed."""

    organization_id: UUID
    brand_id: UUID
    account_ref: str
    realm: Realm
    currency: str = "INR"
    access_token: SecretStr | None = field(default=None, repr=False, compare=False)
    prove: TokenProver | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class SyncWindow:
    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("window end is before its start")

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


@dataclass(frozen=True)
class ObservationDraft:
    """One number as the platform reported it, before measurement stores it."""

    metric_key: str
    period_start: date
    period_end: date
    grain: Grain
    value: int | Decimal | None
    value_status: ValueStatus = "present"
    currency: str | None = None
    channel: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    dimensions: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CommentDraft:
    """One comment on one of the account's posts, as the platform reported it (backlog
    5.6.1). ``author_ref`` is the platform's id for the author; ``parent_ref`` is set for a
    reply to another comment."""

    platform_comment_id: str
    post_ref: str
    author_ref: str
    author_name: str
    text: str
    commented_at: datetime
    parent_ref: str | None = None


@dataclass(frozen=True)
class SyncResult:
    # The platform's response, stored unchanged so every number traces back to it.
    raw: bytes
    content_type: str
    observations: tuple[ObservationDraft, ...]
    # Comments on the account's posts (resource ``post_comments``); numbers stay apart.
    comments: tuple[CommentDraft, ...] = ()


@dataclass(frozen=True)
class Health:
    ok: bool
    detail: str


@dataclass(frozen=True)
class ApprovedAction:
    """An action the gateway allowed. Built only by the gateway's execution step from a
    redeemed execution token (2.5.1 follow-up); connectors receive it, never create it."""

    action_request_id: UUID
    action_type: str
    payload: Mapping[str, Any]
    payload_hash: str
    idempotency_key: str


@dataclass(frozen=True)
class ExecutionResult:
    # "unknown": the platform did not say (timeout after send). Reconcile before retrying.
    status: Literal["succeeded", "failed", "unknown"]
    platform_ref: str | None
    raw: bytes
    error: str | None = None


@dataclass(frozen=True)
class Verification:
    """ "Published" means verified by the platform (CLAUDE.md constraint 9)."""

    verified: bool
    detail: str
    # The post's public address, when the platform gives one.
    url: str | None = None


class ConnectorError(Exception):
    retryable: bool = False


class RateLimitedError(ConnectorError):
    retryable = True

    def __init__(self, retry_after_seconds: float) -> None:
        super().__init__(f"rate limited; retry after {retry_after_seconds:.1f}s")
        self.retry_after_seconds = retry_after_seconds


class TransientError(ConnectorError):
    retryable = True


class AuthExpiredError(ConnectorError):
    """The credential is no longer valid; the integration is flagged for reconnection."""


class PermanentError(ConnectorError):
    """Retrying will not help (bad request, unsupported, refused by policy)."""


@dataclass(frozen=True)
class AccountChoice:
    """A platform account a signed-in person can connect (e.g. an Analytics property)."""

    account_ref: str
    display_name: str
    detail: str = ""


class Connector(Protocol):
    profile: CapabilityProfile

    async def verify_connection(self, account: Account) -> Health: ...

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult: ...

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult: ...

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification: ...


@dataclass(frozen=True)
class PostRead:
    """A post as the platform returns it when read back."""

    platform_ref: str
    url: str | None
    exists: bool
    raw: bytes


class Publisher(Connector, Protocol):
    """A connector that publishes (``profile.publishing`` is set). Platforms take no client
    idempotency key, so before any retry of an ``unknown`` outcome the engine asks
    ``find_published`` whether the first send made a post."""

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None: ...

    async def read_post(self, account: Account, platform_ref: str) -> PostRead: ...


class SignInConnector(Connector, Protocol):
    """A connector reached with a person's sign-in (``profile.oauth_provider`` is set)."""

    async def accounts(
        self, access_token: SecretStr, prove: TokenProver | None = None
    ) -> tuple[AccountChoice, ...]:
        """The accounts this sign-in can reach, for the person to choose from."""
        ...
