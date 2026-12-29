"""The connector contract (INTEGRATION_MATRIX.md §2), v1 subset.

v1 covers what measurement and execution need: capabilities, health, sync, execute and
verify, plus, for platforms reached with a person's sign-in, the accounts a sign-in can
reach (``SignInConnector``; the OAuth flow itself is in ``mos.connectors.oauth``).
Webhooks and reconciliation are added with the first platform connector that needs them.
"""

from collections.abc import Awaitable, Callable, Mapping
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
# How the engine may try again after a send whose outcome was lost (backlog 5.3.x):
# "find": ``find_published`` reads the platform for what the first send made;
# "same_key": the platform takes our idempotency key and returns the first post for a
# repeated send (Mastodon keeps keys for an hour), so ``find_published`` may say None;
# "never": the platform can neither be searched nor take a key (a Discord webhook), so
# ``find_published`` answers "unknown" and the engine stops for a person to check.
Resend = Literal["find", "same_key", "never"]
# The devices Core Web Vitals are read for (CrUX's PHONE and DESKTOP; tablets are left out).
FormFactor = Literal["phone", "desktop"]
BudgetKind = Literal["daily", "lifetime"]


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
    resend: Resend = "find"
    # The platform lets us read a post back (read_post). False where it can't (a Telegram
    # bot can't read a channel's messages): the send's own answer, which names the post,
    # is the verification, and read_post refuses.
    read_back: bool = True
    # The platform fetches the post's pictures and videos itself from links we give (Meta's
    # ``image_url``, ``video_url``, ``file_url``): the engine hands the connector a
    # short-lived download link per file for the one send (``ApprovedAction.media_urls``).
    fetches_media: bool = False

    def format(self, key: str) -> PublishFormat | None:
        return next((f for f in self.formats if f.format == key), None)


@dataclass(frozen=True)
class Website:
    """What a CMS connector changes on a brand's website (backlog 6.2.1).

    Changes go out only through the Action Gateway (``website.content_update`` and
    ``website.publish_new_page``). The connector refuses writes to its ``protected_kinds``
    and ``protected_paths`` itself, whatever the site's protected zones say, as a second
    check after ``mos.website.zones``.
    """

    # Kinds of page it writes ("page", "post"); a new page of each kind gets the address in
    # ``paths`` (``{slug}`` is replaced).
    kinds: tuple[str, ...]
    paths: Mapping[str, str]
    # Kinds the platform has that the product never writes (theme and template code,
    # scripts, redirects, checkout, policies, products), and pages it never writes even
    # though they are ordinary pages there (patterns of ``mos.core.site_paths``).
    protected_kinds: tuple[str, ...]
    protected_paths: tuple[str, ...] = ()
    # How a change is held before it goes live, as the platform names it.
    staging: str = ""
    # The platform keeps revisions (rollback still writes our stored copy back).
    revisions: bool = False
    # The platform read that confirms a change is live ("published means verified").
    verified_by: str = ""
    # The CMS's name as people know it ("WordPress").
    name: str = ""
    # The page fields it writes (of title, body, excerpt, meta_title, meta_description,
    # canonical): a draft that sets another is refused.
    fields: tuple[str, ...] = ("title", "body")
    # Where the CMS serves the sitemap it keeps itself (backlog 6.9.4). The product never
    # writes a sitemap (``*.xml`` is a protected zone): a new page counts as published only
    # once the sitemap read back lists it with its ``lastmod``.
    sitemap_path: str = "/sitemap.xml"
    # The CMS can serve ``/llms.txt`` and adds a new page to it when the publish asks
    # (``llms_txt`` in the payload) within the same execution.
    llms_txt: bool = False
    # The CMS can serve an IndexNow key file at the site's root (``/<key>.txt``), so it can
    # tell IndexNow about a new page (``website.indexnow_notify``).
    key_files: bool = False
    # The CMS serves a new page's JSON-LD (``structured_data`` in the payload, one JSON array
    # of blocks) in a ``<script type="application/ld+json">`` element of its head (6.10.4).
    structured_data: bool = False


@dataclass(frozen=True)
class Email:
    """How an email provider sends a brand's campaigns (backlog 6.5.5).

    Messages go out only through the Action Gateway (``email.send``, batched: one decision
    per campaign, one execution per batch). Every message carries an unsubscribe link and
    one-click ``List-Unsubscribe`` / ``List-Unsubscribe-Post`` headers (RFC 8058); the
    provider refuses a message without them. Providers take no idempotency key, so a
    message whose outcome is unknown is never sent again: its provider events settle it.
    """

    # The provider's name as people know it ("Amazon SES").
    name: str
    # Messages per ``send`` call.
    max_batch: int
    # Provider events it reports per message ("delivery", "bounce", "complaint").
    events: tuple[str, ...] = ()


@dataclass(frozen=True)
class WhatsApp:
    """How a WhatsApp Business Platform connector sends a brand's messages (backlog 6.6).

    Message templates are the brand's, approved by Meta: a new one is submitted for review
    only through the Action Gateway (``whatsapp.template_submit``), and the brand's
    templates and their review status come with the account's sync (resource
    ``message_templates``). Only an approved template is ever sent. Free-form replies go
    only inside the customer service window, which a customer's message opens for
    ``service_window_hours``.
    """

    # The platform's name as people know it ("WhatsApp Business Platform").
    name: str
    # Categories the product submits templates in (never AUTHENTICATION: no one-time codes).
    template_categories: tuple[str, ...] = ("MARKETING", "UTILITY")
    service_window_hours: int = 24
    # Template messages per batch of a broadcast (``whatsapp.broadcast``), at most. The
    # Cloud API takes one message per call; a batch is one execution of the broadcast.
    max_batch: int = 50


@dataclass(frozen=True)
class WebVitals:
    """How a connector reads a website's Core Web Vitals (backlog 6.3.1).

    Field numbers are what real Chrome users experienced: the Chrome UX Report's 75th
    percentile over a rolling 28 days, read daily for the account's origin
    (``https://<account_ref>``) and its tracked pages. Lab numbers are one synthetic load
    of one page, run when a person asks (PageSpeed Insights). The two have separate metric
    keys (``field_*`` and ``lab_*``, ``mos.connectors.web_vitals``), so no value ever
    mixes them, and phones and desktops are never combined either.
    """

    # The service's name as people know it ("Chrome UX Report and PageSpeed Insights").
    name: str
    form_factors: tuple[FormFactor, ...] = ("phone", "desktop")
    # Days each field number covers (CrUX's collection period).
    window_days: int = 28
    # Pages of the origin read each day beside the origin itself.
    max_tracked: int = 25
    # Lab runs on demand (``VitalsReader.lab_run``).
    lab: bool = True


@dataclass(frozen=True)
class PageNumbers:
    """How a connector reads numbers for single pages of a website (backlog 6.3.2): a
    sync resource that reads each of the account's tracked pages (``Account.tracked_urls``)
    on its own, with entity ``page`` and the page's URL (``mos.connectors.pages``). Which
    pages an account may read is the connector's rule (``PageReader.page_address``)."""

    # The resource that reads the tracked pages.
    resource: str
    # Pages read on each sync.
    max_tracked: int = 25


@dataclass(frozen=True)
class Ads:
    """How an ad platform connector runs a brand's paid campaigns (backlog 7.2).

    Every change goes through the Action Gateway: ``ads.create_campaign`` makes a campaign
    paused with a platform-side limit no higher than what the gateway reserved (Meta: the
    campaign's spend cap; Google: a total budget, or a daily budget whose month is
    reserved at the platform's monthly most), reads it back and only then turns it on;
    ``ads.budget_change`` sets its budget for the days left; ``ads.pause`` stops it. The
    payloads are the product's own (``mos.connectors.ads``), the same on every platform.
    Spend is read per campaign and day in the ad account's time zone (resource
    ``campaign_spend``); a day may still change for ``settlement_days`` after it ends.
    """

    # The platform's name as people know it ("Meta Ads").
    name: str
    budget_kinds: tuple[BudgetKind, ...]
    # The platform's own objectives (Meta's ``OUTCOME_*``) or campaign types (Google's
    # advertising channel types) a campaign may be made with; the first is the default.
    objectives: tuple[str, ...]
    # The most one day may spend, as a fraction of a daily budget (numerator, denominator):
    # Meta (5, 4), "up to 25% more"; Google (2, 1), "up to twice".
    day_most: tuple[int, int]
    # The most one calendar month may spend, as a fraction of a daily budget; None when it is
    # only the days times the day's most. Google: (152, 5), "no more than 30.4 times".
    month_most: tuple[int, int] | None = None
    # Whether a campaign carries a spending cap of its own beside its budget (Meta's
    # ``spend_cap``); without one the budget is the platform's only limit.
    spend_cap: bool = False
    # Days after a launch during which the product changes nothing but a pause, while the
    # platform learns (backlog 7.4.2). Google: Smart Bidding's "Learning" status "never
    # lasts more than 7 days"; Meta reports learning per ad set (``learning_stage_info``:
    # LEARNING, SUCCESS, FAIL) after a launch or a significant edit. Both twins hold 7.
    learning_days: int = 7
    # What of the product's audience (``mos.connectors.ads.Audience``) the platform's ad
    # groups take, as its docs describe: locations (countries), local_places (states and
    # cities, ``mos.core.places``), ages, genders, languages, interests.
    # A field not here is refused, never dropped.
    audience_fields: frozenset[str] = frozenset({"locations", "ages"})
    # Ages the platform targets in ranges: a range starts on one of these and ends the
    # year before the next (the last is "and over"). None: any whole year in 13..65.
    age_steps: tuple[int, ...] | None = None
    # The objectives (campaign types) whose campaigns carry ad groups the product makes,
    # and those whose ad groups carry ads made from approved creative.
    ad_group_objectives: frozenset[str] = frozenset()
    ad_objectives: frozenset[str] = frozenset()
    # Ads that open a chat with the brand's WhatsApp number instead of a website (Meta:
    # click-to-WhatsApp ads), and ads with a form inside them (Meta: lead ads): the
    # objectives whose campaigns carry such an ad group and ad. Empty: not offered.
    chat_objectives: frozenset[str] = frozenset()
    form_objectives: frozenset[str] = frozenset()

    def objectives_for(self, destination: str) -> frozenset[str]:
        """The objectives whose ads made here send people to ``destination``
        (``mos.connectors.ads.DESTINATIONS``)."""
        if destination == "whatsapp":
            return self.chat_objectives
        if destination == "lead_form":
            return self.form_objectives
        return self.ad_objectives


@dataclass(frozen=True)
class TokenField:
    """One thing a person pastes to connect an account with a token (``TokenSignIn``)."""

    key: str
    label: str
    # Where to find it on the platform, in plain words.
    help: str
    # Sealed in the vault and never shown again (a token); otherwise kept as typed (a
    # server address, a channel name).
    secret: bool = True
    # A pattern the value must match (Python ``re.fullmatch``), checked before any call.
    pattern: str | None = None


@dataclass(frozen=True)
class TokenSignIn:
    """A platform connected with a token the person pastes, not an OAuth sign-in: a
    Telegram bot token, a Discord webhook link, a Mastodon access token. The connector
    turns the fields into the account and the secret it is reached with
    (``TokenConnector.token_account``); the secret is sealed in the vault under the
    platform's key, like an OAuth grant, and opened only in the connector worker."""

    fields: tuple[TokenField, ...]
    # The official page that says how to make the token, shown beside the form.
    how_to: str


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
    # Resources read again every couple of minutes, up to and including today, while the
    # brand wants instant replies (First Hello): comments, so a reply need not wait for the
    # next scheduled round. Each read is one small window, within the platform's limits.
    fast_resources: tuple[str, ...] = ()
    # Days the platform may still change after the day ends: scheduled syncs read them
    # again, and the source a connected account fills settles after them.
    settlement_days: int = 0
    # Platforms reached with a person's sign-in: the provider (mos.connectors.oauth) and
    # the scopes it must grant. None for simulated platforms.
    oauth_provider: str | None = None
    oauth_scopes: tuple[str, ...] = ()
    # Asked for at sign-in too, but a sign-in without them still connects: what needs them
    # (comments before Meta's App Review) says why it can't be done instead.
    oauth_optional_scopes: tuple[str, ...] = ()
    # Reached with the deployment's own cloud role, not a person's sign-in (Amazon SES):
    # such an account connects without a sign-in, checked by ``verify_connection``.
    deployment_access: bool = False
    # The measurement source kind its accounts fill (data_source.kind), when it is not the
    # platform key: several Meta platforms fill "meta_insights" sources.
    source_kind: str | None = None
    # What it publishes, and how (backlog 5.1.1); None for read-only connectors.
    publishing: Publishing | None = None
    # What it changes on a website (backlog 6.2.1); None for everything but CMS connectors.
    website: Website | None = None
    # How it sends email campaigns (backlog 6.5.5); None for everything but email providers.
    email: Email | None = None
    # How it reads Core Web Vitals (backlog 6.3.1); None for everything else.
    web_vitals: WebVitals | None = None
    # How it reads numbers for single pages (backlog 6.3.2); None for everything else.
    page_numbers: PageNumbers | None = None
    # How it sends WhatsApp messages (backlog 6.6); None for everything else.
    whatsapp: WhatsApp | None = None
    # How it runs paid campaigns (backlog 7.2); None for everything but ad platforms.
    ads: Ads | None = None
    # Connected with a pasted token instead of an OAuth sign-in; None for the rest.
    token_sign_in: TokenSignIn | None = None

    @property
    def credential_provider(self) -> str | None:
        """The vault provider key of the credential its calls need, or None when its
        accounts need none (simulated, or the deployment's own role): the OAuth provider,
        or the platform itself for a pasted token."""
        if self.oauth_provider is not None:
            return self.oauth_provider
        return self.platform if self.token_sign_in is not None else None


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
    # Pages of the account's site its reads cover beside the site itself (Core Web Vitals'
    # tracked pages, backlog 6.3.1; a page numbers resource's pages, 6.3.2), as full HTTPS
    # URLs.
    tracked_urls: tuple[str, ...] = ()
    # The IANA zone a simulated (practice) account counts its days in: the brand's own.
    # A real platform reports its account's zone itself: None.
    time_zone: str | None = None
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
    # A private message is kept the same way, on its own channel (``instagram_dm`` or
    # ``messenger``), with ``post_ref`` its conversation; None keeps the account's channel.
    channel: str | None = None


@dataclass(frozen=True)
class EmailEvent:
    """What an email provider reports about a message it took (backlog 6.5.4), by the
    message's key: delivered; bounced (``permanent``: the address cannot receive mail;
    ``transient``: it may later); or complained of (marked as spam). The provider's own
    event id makes a second delivery of the same event change nothing. ``provider_ref`` is
    the provider's id of the message, which a message whose answer was lost learns here."""

    provider_event_id: str
    message_key: str
    kind: Literal["delivery", "bounce", "complaint"]
    occurred_at: datetime
    bounce_type: Literal["permanent", "transient"] | None = None
    detail: str | None = None
    provider_ref: str | None = None


@dataclass(frozen=True)
class ReviewRead:
    """One review of the brand's business listing or app, as the platform returned it
    (growth backlog G.2.1): the platform's id, the star rating (1 to 5), the text (empty for
    a rating alone), the reviewer's public name, when it was written or last changed, and the
    brand's reply if it has one. Never more about the reviewer."""

    platform_review_id: str
    rating: int
    text: str
    author_name: str
    reviewed_at: datetime
    reply_text: str | None = None
    replied_at: datetime | None = None
    language: str | None = None


# A template's review status as the product keeps it (Meta's statuses mapped by the
# connector): only ``approved`` is ever sent.
TemplateStatus = Literal["pending", "approved", "rejected", "paused", "disabled", "deleted"]


@dataclass(frozen=True)
class TemplateRead:
    """A message template as the WhatsApp Business Platform returns it (backlog 6.6.1): its
    id, name and language (a template is one name in one language), category, status as
    the product keeps it and the platform's own word for it, why it was rejected or paused,
    and its components (header, body, footer, buttons) as the platform returns them."""

    ref: str
    name: str
    language: str
    category: str
    status: TemplateStatus
    platform_status: str
    components: tuple[Mapping[str, Any], ...]
    reason: str | None = None


@dataclass(frozen=True)
class InboundMessage:
    """One message a customer sent the brand's WhatsApp number (backlog 6.6.3), as the
    platform reported it. Meta names the sender by a business-scoped user id (``user_id``)
    and, when it shares one, a phone number (``wa_id``, digits with the country code). Kinds
    other than text keep a short description (``text`` "(image)"). Each opens the customer
    service window for 24 hours."""

    platform_message_id: str
    wa_id: str | None
    user_id: str | None
    profile_name: str
    kind: str
    text: str
    sent_at: datetime
    # The ad the customer tapped to start the chat (Meta's ``referral``, on messages sent
    # through a click-to-WhatsApp ad): its id, and the click id when Meta gives one.
    ad_ref: str | None = None
    ad_click_ref: str | None = None


@dataclass(frozen=True)
class LeadRead:
    """One person's answers to a form inside an ad (Meta: a lead), as the platform gave
    them: the lead's own id, the form and ad it came through, when it was sent, each
    answer by its question (``full_name``, ``email``, ``phone``, ``city`` or the form's own
    key) and whether the consent box was ticked (None: the form had none)."""

    platform_lead_id: str
    form_ref: str
    ad_ref: str | None
    created_at: datetime
    answers: Mapping[str, str]
    consented: bool | None = None


# What became of a message the business sent, as Meta's status webhooks say (``played`` is
# kept as ``read``): ``sent`` only means Meta took it.
DeliveryStatus = Literal["sent", "delivered", "read", "failed"]


@dataclass(frozen=True)
class MessageStatus:
    """What the platform reports about a message the business sent (backlog 6.6.2), by the
    platform's message id and, for a broadcast's message, our key (its callback data). Never
    the recipient's number. ``pricing_type`` and ``pricing_category`` are Meta's pricing
    object as given (``regular`` is charged once delivered; ``free_customer_service`` is
    not), on one status of the message only; a failed status has an error instead."""

    platform_message_id: str
    status: DeliveryStatus
    at: datetime
    key: str | None = None
    pricing_type: str | None = None
    pricing_category: str | None = None
    error_code: int | None = None
    error: str | None = None


@dataclass(frozen=True)
class SpendDay:
    """What one campaign spent on one day in the ad account's time zone, as the platform
    reports it now (it may still change for ``settlement_days``)."""

    campaign_ref: str
    day: date
    spend_minor: int
    impressions: int | None = None
    clicks: int | None = None


@dataclass(frozen=True)
class AdSpendRead:
    """An ad account's spend per campaign and day (resource ``campaign_spend``), for the
    budget ledger (backlog 7.1.3). ``today`` is the platform's day in the account's time
    zone when it was read: a day older than ``settlement_days`` before it is final."""

    currency: str
    time_zone: str
    today: date
    days: tuple[SpendDay, ...]


@dataclass(frozen=True)
class SyncResult:
    # The platform's response, stored unchanged so every number traces back to it.
    raw: bytes
    content_type: str
    observations: tuple[ObservationDraft, ...]
    # Comments on the account's posts (resource ``post_comments``); numbers stay apart.
    comments: tuple[CommentDraft, ...] = ()
    # An email provider's events (resource ``email_events``), never with an address.
    email_events: tuple[EmailEvent, ...] = ()
    # Reviews of the brand's listing or app (resource ``reviews``, growth G.2.1).
    reviews: tuple[ReviewRead, ...] = ()
    # The account's WhatsApp message templates (resource ``message_templates``), all of them.
    whatsapp_templates: tuple[TemplateRead, ...] | None = None
    # Messages customers sent the account's WhatsApp number (resource ``messages``).
    whatsapp_messages: tuple[InboundMessage, ...] = ()
    # What became of the messages the number sent (resource ``messages`` too).
    whatsapp_statuses: tuple[MessageStatus, ...] = ()
    # An ad account's spend per campaign and day (resource ``campaign_spend``), for the
    # budget ledger; the same numbers go to measurement as observations.
    ad_spend: AdSpendRead | None = None
    # Leads from the forms in the account's ads (resource ``ad_leads``).
    ad_leads: tuple[LeadRead, ...] = ()
    # Called once what the sync returned is committed, for sources that hand each item over
    # once (Amazon SES events from an SQS queue are deleted here). Not called when storing
    # failed, so the source gives the items again; their ids make the second time a no-op.
    acknowledge: Callable[[], Awaitable[None]] | None = field(
        default=None, repr=False, compare=False
    )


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
    # 0, or which batch of a batched action this execution sends (email.send).
    batch: int = 0
    # Whom a one-to-one message goes to (whatsapp.reply: a phone number with its country
    # code, or Meta's user id). The engine gives it to the worker for one call from the
    # brand's contacts; it is never part of the request, so it stays out of the audit log.
    recipient: str | None = None
    # Short-lived download links to the post's files, in the order of ``payload["media"]``,
    # for a platform that fetches them itself (``Publishing.fetches_media``). The engine
    # makes them for one send; like ``recipient`` they are never part of the request.
    media_urls: tuple[str, ...] = field(default=(), repr=False, compare=False)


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


PageStatus = Literal["live", "draft"]


@dataclass(frozen=True)
class SiteInfo:
    """The website a CMS account serves, as the platform reports it."""

    base_url: str
    name: str
    raw: bytes


@dataclass(frozen=True)
class PageRead:
    """A page or post as the CMS returns it. ``version`` is the platform's marker for this
    version of it (a revision id or a modified time); ``fields`` holds the text we change
    (title, body, excerpt, meta_title, meta_description)."""

    ref: str
    kind: str
    path: str
    status: PageStatus
    version: str
    fields: Mapping[str, str]
    url: str | None
    raw: bytes


@dataclass(frozen=True)
class PublicPage:
    """What the public address answered when fetched."""

    url: str
    status_code: int
    body: str


@dataclass(frozen=True)
class SitemapEntry:
    """One ``<url>`` of a sitemap: its ``<loc>`` and ``<lastmod>``, when it has one."""

    loc: str
    lastmod: datetime | None


@dataclass(frozen=True)
class SitemapRead:
    """The CMS's sitemap as read back: its address, the pages it lists and the raw XML.
    A sitemap index is followed by the connector, so ``entries`` holds pages only."""

    url: str
    entries: tuple[SitemapEntry, ...]
    raw: bytes


class SiteConnector(Connector, Protocol):
    """A CMS connector (``profile.website`` is set). Before a retry of an ``unknown``
    outcome the engine asks ``find_made`` whether the first send made or changed the page,
    as with ``Publisher.find_published``."""

    async def site(self, account: Account) -> SiteInfo: ...

    async def pages(self, account: Account) -> tuple[PageRead, ...]: ...

    async def read_page(self, account: Account, ref: str) -> PageRead | None: ...

    async def find_made(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None: ...

    async def fetch_public(self, account: Account, path: str) -> PublicPage: ...

    async def read_sitemap(self, account: Account) -> SitemapRead: ...


@dataclass(frozen=True)
class SendingDomain:
    """Whether the provider may send as the brand's domain: SPF, DKIM and DMARC records as
    the provider reads them. A campaign is sent only when all three hold."""

    domain: str
    spf: bool
    dkim: bool
    dmarc: bool
    detail: str = ""

    @property
    def ready(self) -> bool:
        return self.spf and self.dkim and self.dmarc


@dataclass(frozen=True)
class EmailMessage:
    """One message to one recipient. ``key`` is its idempotency key (campaign and contact)
    and comes back on the provider's events for it."""

    key: str
    to: str
    from_address: str
    from_name: str
    subject: str
    text: str
    # The approved content's hash: the connector refuses a message whose content is not
    # the one the gateway decided on.
    content_hash: str
    # ``List-Unsubscribe`` and ``List-Unsubscribe-Post`` at least.
    headers: Mapping[str, str]
    preheader: str = ""
    reply_to: str | None = None
    # The campaign it belongs to. Providers tag the message with it (SES message tags) and
    # report their numbers per campaign (backlog 6.5.6).
    campaign_ref: str = ""


@dataclass(frozen=True)
class CrmRecord:
    """One contact to create or update in the brand's CRM (growth backlog EG.5), matched by
    email address. ``key`` is the contact's id; the address reaches the connector only here,
    for the one call, never in the request or the audit log."""

    key: str
    email: str
    name: str | None
    phone: str | None
    lead_score: int
    band: str


@dataclass(frozen=True)
class MessageResult:
    key: str
    # "unknown": it may have gone; never sent again (provider events settle it). "unsent":
    # never given to the provider (the batch stopped before it, at a rate limit or a lost
    # answer), so a later batch may send it.
    status: Literal["sent", "failed", "unknown", "unsent"]
    provider_ref: str | None
    error: str | None = None


@dataclass(frozen=True)
class TemplateMessage:
    """One approved template to one recipient, a message of a broadcast (backlog 6.6.2).
    ``key`` is its idempotency key (broadcast and contact); the connector sends it as the
    message's callback data, so the platform's status webhooks name it."""

    key: str
    # Digits with the country code ("919800000101").
    to: str
    template_name: str
    language: str


@dataclass(frozen=True)
class WhatsAppBusinessRead:
    """The WhatsApp Business Account a number belongs to, as the platform reads it: the
    currency Meta charges it in, and its messaging limit (unique customers it may message
    outside a customer service window in a moving 24 hours, shared by every number of the
    business portfolio; None when unlimited)."""

    name: str
    currency: str
    messaging_limit: int | None
    platform_limit: str


class WhatsAppConnector(Connector, Protocol):
    """A WhatsApp Business Platform connector (``profile.whatsapp`` is set). Template names
    are unique per language, so before a retry of an ``unknown`` submission the worker asks
    ``find_made`` whether the first one made the template; for a reply (``whatsapp.reply``)
    it looks for the message sent for the same reply (``payload["reply_id"]``)."""

    async def templates(self, account: Account) -> tuple[TemplateRead, ...]: ...

    async def find_made(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None: ...

    async def business(self, account: Account) -> WhatsAppBusinessRead: ...

    async def send_templates(
        self, account: Account, action: ApprovedAction, messages: tuple[TemplateMessage, ...]
    ) -> tuple[MessageResult, ...]:
        """Sends one batch of an allowed ``whatsapp.broadcast``, one call per message, in
        order: a result for each. A message whose answer is lost is ``unknown`` and the ones
        after it ``unsent``, as after a rate limit. Raises ``RateLimitedError`` or
        ``AuthExpiredError`` only before the first message, and ``PermanentError`` before
        sending anything when a message is not the template the broadcast decided on."""
        ...


@dataclass(frozen=True)
class AdBudget:
    """A campaign's budget in the ad account's currency, in minor units: ``daily`` is an
    average per day (a day may spend up to ``Ads.day_most`` of it), ``lifetime`` the most
    over the campaign's days."""

    kind: BudgetKind
    amount_minor: int


AdAccountStatus = Literal["active", "pending", "disabled", "closed"]
AdCampaignStatus = Literal["active", "paused", "removed"]


@dataclass(frozen=True)
class AdAccountRead:
    account_ref: str
    name: str
    currency: str
    # The IANA zone the platform's days are in ("Asia/Kolkata").
    time_zone: str
    status: AdAccountStatus
    detail: str = ""


@dataclass(frozen=True)
class AdCampaignRead:
    ref: str
    name: str
    status: AdCampaignStatus
    budget: AdBudget | None
    # The campaign's own cap on everything it spends (Meta), in minor units.
    spend_cap_minor: int | None = None
    first_day: date | None = None
    last_day: date | None = None
    # What the product named it by (``mos.connectors.ads.tag``), for campaigns it made.
    tag: str | None = None


AdGroupStatus = Literal["active", "paused", "removed"]


@dataclass(frozen=True)
class AdRead:
    """An ad in an ad group (Meta: an ad; Google: an ad group ad), with the creative it
    shows and the platform's ids of its uploaded images (Meta: image hashes; Google: asset
    resource names)."""

    ref: str
    name: str
    status: AdGroupStatus
    creative_ref: str | None
    image_refs: tuple[str, ...] = ()
    tag: str | None = None
    # The platform's own state, as it reports it (Meta's effective_status, say).
    detail: str = ""
    # Where it sends people (``mos.connectors.ads.DESTINATIONS``), as read back, and the
    # platform's id of the form inside it (Meta: the lead form).
    destination: str = "website"
    form_ref: str | None = None


@dataclass(frozen=True)
class AdGroupRead:
    """A campaign's ad group (Meta: an ad set; Google: an ad group) with its audience in
    the product's own shape (``mos.connectors.ads.Audience.stored``) and its ads."""

    ref: str
    campaign_ref: str
    name: str
    status: AdGroupStatus
    audience: Mapping[str, Any]
    ads: tuple[AdRead, ...] = ()
    tag: str | None = None


class AdsConnector(Connector, Protocol):
    """An ad platform connector (``profile.ads`` is set). Platforms take no idempotency key
    for campaigns, so before a retry of an ``unknown`` creation the worker asks
    ``find_made``, which finds the campaign by its tag (``payload["campaign_key"]``); a
    budget change or pause is found when the campaign already reads as asked."""

    async def ad_account(self, account: Account) -> AdAccountRead: ...

    async def campaigns(self, account: Account) -> tuple[AdCampaignRead, ...]: ...

    async def spend(self, account: Account, window: SyncWindow) -> tuple[SpendDay, ...]: ...

    async def ad_groups(self, account: Account, campaign_ref: str) -> tuple[AdGroupRead, ...]: ...

    async def find_made(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None: ...


class EmailSender(Connector, Protocol):
    """An email provider (``profile.email`` is set)."""

    async def domain(self, account: Account) -> SendingDomain: ...

    async def send(
        self, account: Account, action: ApprovedAction, messages: tuple[EmailMessage, ...]
    ) -> tuple[MessageResult, ...]:
        """Sends one batch of an allowed ``email.send``: a result for each message, in order.
        Raises ``RateLimitedError`` or ``AuthExpiredError`` before sending anything."""
        ...


class CrmWriter(Connector, Protocol):
    """A CRM (``integration.crm_sync`` in ``profile.actions``): HubSpot or Zoho CRM."""

    async def upsert_contacts(
        self, account: Account, action: ApprovedAction, records: tuple[CrmRecord, ...]
    ) -> tuple[MessageResult, ...]:
        """Creates or updates each record, matched by email: a result for each, in order,
        ``provider_ref`` the CRM's id for the contact. Raises ``RateLimitedError`` or
        ``AuthExpiredError`` before writing anything."""
        ...


class VitalsReader(Connector, Protocol):
    """A Core Web Vitals connector (``profile.web_vitals`` is set). Field numbers come with
    the account's sync; a lab run is one synthetic load of one page, on demand."""

    async def lab_run(self, account: Account, url: str, form_factor: FormFactor) -> SyncResult:
        """One lab run of ``url`` (on the account's origin) as a phone or a desktop loads it:
        lab observations for the day it ran, and the service's answer as the raw payload."""
        ...


class PageReader(Connector, Protocol):
    """A connector that reads single pages (``profile.page_numbers`` is set)."""

    def page_address(self, account_ref: str, value: str) -> str:
        """``value`` as the page address this account reads (a full HTTPS URL), or
        ``AddressError`` (``mos.connectors.pages``) when the account cannot read it: a page
        outside a Search Console property, say."""
        ...


@dataclass(frozen=True)
class TokenGrant:
    """What a pasted token reaches: the one account it connects and the secret its calls
    are made with (sealed in the vault; never stored anywhere else)."""

    account: AccountChoice
    secret: SecretStr


class TokenConnector(Connector, Protocol):
    """A connector connected with a pasted token (``profile.token_sign_in`` is set)."""

    async def token_account(self, fields: Mapping[str, str]) -> TokenGrant:
        """Check the pasted fields with the platform and say which account they reach.
        Raises ``AuthExpiredError`` when the platform refuses the token and
        ``PermanentError`` when the fields cannot be used."""
        ...


def deployment_ready(connector: Connector) -> bool:
    """False when the deployment is not set up for the platform yet (Google Ads until its
    Cloud project has production access): such a platform is listed but cannot be
    connected. A connector says so with a ``ready`` property; one without it is always
    ready."""
    return bool(getattr(connector, "ready", True))


class SignInConnector(Connector, Protocol):
    """A connector reached with a person's sign-in (``profile.oauth_provider`` is set)."""

    async def accounts(
        self, access_token: SecretStr, prove: TokenProver | None = None
    ) -> tuple[AccountChoice, ...]:
        """The accounts this sign-in can reach, for the person to choose from."""
        ...
