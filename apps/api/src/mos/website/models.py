"""Sites, their protected zones (backlog 6.1.1) and changes to their pages (6.1.2)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# cms: changed through a connected CMS account. assisted: no access; a person makes changes.
MODES = ("cms", "assisted")
STATUSES = ("active", "archived")
ZONE_KINDS = ("path", "resource")
# A site change: an update of a page the CMS has, a new page, or the rollback of a
# published change (the page as it was written back, or a new page taken off the site).
CHANGE_KINDS = ("update", "new", "rollback")
# draft: written, not yet sent for review. in_review: its checks ran; a person decides.
# approved: may be published. rejected, superseded: final. queued: a person asked to publish
# it (6.1.4); awaiting_approval: the gateway wants an approval first; unknown: sent, the
# outcome not known yet. published: the CMS's read and the public address show it. failed:
# refused or not verified, with the reason. rolled_back: its rollback was published.
CHANGE_STATUSES = (
    "draft",
    "in_review",
    "approved",
    "rejected",
    "superseded",
    "queued",
    "awaiting_approval",
    "unknown",
    "published",
    "failed",
    "rolled_back",
)
CHANGE_OPEN = ("draft", "in_review", "approved")
IN_FLIGHT = ("queued", "awaiting_approval", "unknown")
SENT = (*IN_FLIGHT, "published", "failed", "rolled_back")
# Nothing more for the SiteChange workflow to do.
SETTLED = ("rejected", "superseded", "published", "failed", "rolled_back")
MAX_CHANGE_CLAIMS = 20
MAX_PUBLISH_ATTEMPTS = 5
# A technical audit's issues (backlog 6.3.3): how much each matters, and whether a later
# read found it gone.
SEVERITIES = ("high", "medium", "low")
ISSUE_STATUSES = ("open", "fixed")
ISSUE_KINDS = (
    "http_error",
    "unreachable",
    "redirect",
    "noindex",
    "missing_title",
    "duplicate_title",
    "missing_description",
    "duplicate_description",
    "missing_canonical",
    "multiple_canonicals",
    "canonical_off_site",
    "canonical_broken",
    "broken_link",
    "no_sitemap",
    "not_in_sitemap",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Site(IdMixin, TimestampMixin, Base):
    """A brand's website. With a CMS account its address is the one the CMS reports, so the
    domain is verified; without one (assisted) a person gives it and it is not."""

    __tablename__ = "site"
    __table_args__ = (
        brand_fk(),
        # The target of brand-scoped references (zones; site changes later).
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        CheckConstraint("mode IN ('cms', 'assisted')", name="mode_valid"),
        CheckConstraint("status IN ('active', 'archived')", name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("base_url LIKE 'https://%'", name="https_only"),
        CheckConstraint("indexnow_key ~ '^[A-Za-z0-9-]{8,128}$'", name="indexnow_key_valid"),
        CheckConstraint(
            "(mode = 'cms') = (integration_account_id IS NOT NULL AND platform IS NOT NULL"
            " AND domain_verified_at IS NOT NULL)",
            name="cms_has_account",
        ),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="archived_has_time"
        ),
        CheckConstraint(
            "jsonb_typeof(page_account_ids) = 'array'"
            " AND jsonb_array_length(page_account_ids) <= 4",
            name="page_accounts_list",
        ),
        # One active site per domain per brand, and a CMS account backs one active site.
        Index(
            "uq_site_domain_active",
            "brand_id",
            "domain",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "uq_site_account_active",
            "integration_account_id",
            unique=True,
            postgresql_where=text("status = 'active' AND integration_account_id IS NOT NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str] = mapped_column(String(300))
    domain: Mapped[str] = mapped_column(String(253))
    mode: Mapped[str] = mapped_column(String(10))
    integration_account_id: Mapped[UUID | None]
    platform: Mapped[str | None] = mapped_column(String(60))
    domain_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), default="active")
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    # Accounts that read single pages of the site (Search Console, Google Analytics; backlog
    # 6.3.2), as account ids in the brand. A change's page is tracked by them once live.
    page_account_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # The site's IndexNow key (backlog 6.9.4), made when a new page is first notified. It is
    # public by design (the site serves it at /<key>.txt), so it is kept here, not in the
    # vault.
    indexnow_key: Mapped[str | None] = mapped_column(String(128))


class SiteZone(IdMixin, TimestampMixin, Base):
    """A protected zone a brand added to its site: pages (a path pattern) or a kind of
    resource the product must never change. The default zones are code
    (``mos.website.zones.DEFAULTS``) and are not stored, so they cannot be removed."""

    __tablename__ = "site_zone"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("kind IN ('path', 'resource')", name="kind_valid"),
        CheckConstraint("(removed_at IS NULL) = (removed_by IS NULL)", name="removed_has_person"),
        Index(
            "uq_site_zone_active",
            "site_id",
            "kind",
            "pattern",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10))
    pattern: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(300))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class SiteChange(IdMixin, TimestampMixin, Base):
    """A versioned draft of one page of a site (backlog 6.1.2): an update of a page the CMS
    has, with the page as it was when drafted (its fields, the CMS's version marker and a
    hash), or a new page at the address the CMS will give it. Its text never changes once
    written (a trigger keeps it so): a newer draft for the same page supersedes it. Its
    checks (6.1.3) are kept with it; a person other than its writer approves it."""

    __tablename__ = "site_change"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
        ),
        # Checked at commit: the older change is marked before the newer one is inserted.
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "superseded_by_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint(_in("kind", CHANGE_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", CHANGE_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("jsonb_typeof(fields) = 'object'", name="fields_object"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "rollback_of_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        UniqueConstraint("organization_id", "idempotency_key"),
        CheckConstraint(
            "(kind IN ('update', 'rollback')) = (page_ref IS NOT NULL AND before IS NOT NULL"
            " AND before_version IS NOT NULL AND before_hash IS NOT NULL)"
            " AND (kind = 'new') = (slug IS NOT NULL)"
            " AND (kind = 'rollback') = (rollback_of_id IS NOT NULL)",
            name="kind_has_its_page",
        ),
        CheckConstraint(
            f"kind = 'rollback' OR NOT {_in('status', SENT)} OR decided_at IS NOT NULL",
            name="sent_was_approved",
        ),
        CheckConstraint(
            f"NOT {_in('status', SENT)}"
            " OR (requested_by IS NOT NULL AND idempotency_key IS NOT NULL)",
            name="sent_has_requester",
        ),
        CheckConstraint(
            "status <> 'published' OR (verified_at IS NOT NULL AND published_ref IS NOT NULL)",
            name="published_is_verified",
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_PUBLISH_ATTEMPTS}", name="attempts_range"),
        CheckConstraint(
            "status NOT IN ('in_review', 'approved', 'rejected') OR qa IS NOT NULL",
            name="reviewed_has_checks",
        ),
        CheckConstraint(
            "status NOT IN ('approved', 'rejected')"
            " OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="decided_has_person",
        ),
        CheckConstraint(
            "decided_by IS NULL OR decided_by <> created_by", name="creator_not_reviewer"
        ),
        # Only a new blog post goes live in an agent's name (6.9.3).
        CheckConstraint(
            "requested_by_agent IS NULL OR (kind = 'new' AND page_kind = 'post')",
            name="agent_asks_for_posts",
        ),
        CheckConstraint(
            "(status = 'superseded') = (superseded_by_id IS NOT NULL)",
            name="superseded_names_newer",
        ),
        # One open change per page of a site.
        Index(
            "uq_site_change_open",
            "site_id",
            "path",
            unique=True,
            postgresql_where=text(_in("status", CHANGE_OPEN)),
        ),
        CheckConstraint(f"cardinality(claim_ids) <= {MAX_CHANGE_CLAIMS}", name="claims_limited"),
        # One change on its way to the site per page.
        Index(
            "uq_site_change_in_flight",
            "site_id",
            "path",
            unique=True,
            postgresql_where=text(_in("status", IN_FLIGHT)),
        ),
        Index("ix_site_change_site", "site_id", "created_at"),
        # A new page made from approved content (6.4.1): the website adaptation it shows.
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        CheckConstraint("adaptation_id IS NULL OR kind = 'new'", name="adaptation_is_new_page"),
        Index(
            "ix_site_change_adaptation",
            "adaptation_id",
            postgresql_where=text("adaptation_id IS NOT NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10))
    # The CMS's kind of page ("page", "post"), its id (an update), its address (normalized;
    # for a new page, the one the CMS gives) and, for a new page, the slug asked for.
    page_kind: Mapped[str] = mapped_column(String(40))
    page_ref: Mapped[str | None] = mapped_column(String(200))
    path: Mapped[str] = mapped_column(String(2000))
    slug: Mapped[str | None] = mapped_column(String(100))
    # The page's text after the change: title, body (HTML), excerpt, meta_title,
    # meta_description, canonical.
    fields: Mapped[dict[str, str]] = mapped_column(JSONB)
    # Approved claims that back the figures in it (creative claims).
    claim_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), default=list)
    # An update: the page as the CMS returned it when drafted ({fields, version, url,
    # read_at}), its version marker, and the sha256 of its fields.
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    before_version: Mapped[str | None] = mapped_column(String(200))
    before_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20))
    # The newest run of its checks (mos.website.checks): {stage, outcome, checks, registry,
    # at}.
    qa: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(1000))
    superseded_by_id: Mapped[UUID | None]
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
    # Publishing (6.1.4): the change this one rolls back; who asked to publish it, when, and
    # the key of that request; one gateway request per attempt (the newest kept); the page
    # as the CMS returned it once published (its id, version marker and public address).
    rollback_of_id: Mapped[UUID | None]
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when a trend page goes live under the brand's autonomy setting (backlog 6.9.3):
    # the agent the gateway is asked as (``id@version``). ``requested_by`` is then the person
    # who started the trend page, as whom a rollback is asked.
    requested_by_agent: Mapped[str | None] = mapped_column(String(80))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    action_request_id: Mapped[UUID | None]
    published_ref: Mapped[str | None] = mapped_column(String(200))
    published_version: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(2000))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    # A new page drafted from an approved website adaptation (6.4.1), or None.
    adaptation_id: Mapped[UUID | None]


# What became of each step that makes a new page found at once (backlog 6.9.4).
FOLLOW_UP_STEPS = ("sitemap", "llms_txt", "search_console", "indexnow")
# done: the step happened and was verified. failed: tried, not done (the reason says why).
# skipped: not tried (nothing to do it with, or a zone covers it). held: the gateway did not
# allow it to run now (refused, or a policy rule asked for an approval).
FOLLOW_UP_OUTCOMES = ("done", "failed", "skipped", "held")


class SiteChangeFollowUp(IdMixin, Base):
    """One step after a new page was published and verified: its sitemap listing, its line
    in llms.txt, the Search Console sitemap resubmission (one per linked account) and the
    IndexNow notification. A step that fails never undoes the page. Written once."""

    __tablename__ = "site_change_follow_up"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "step IN ('sitemap', 'llms_txt', 'search_console', 'indexnow')", name="step_valid"
        ),
        CheckConstraint("outcome IN ('done', 'failed', 'skipped', 'held')", name="outcome_valid"),
        Index(
            "uq_site_change_follow_up_step",
            "site_change_id",
            "step",
            text("coalesce(integration_account_id, '00000000-0000-0000-0000-000000000000')"),
            unique=True,
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_change_id: Mapped[UUID]
    step: Mapped[str] = mapped_column(String(20))
    # The account it went through (Search Console per linked account; the CMS for IndexNow).
    integration_account_id: Mapped[UUID | None] = mapped_column(Uuid)
    outcome: Mapped[str] = mapped_column(String(10))
    detail: Mapped[str] = mapped_column(String(1000))
    action_request_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# A proposed internal link to a new page (backlog 6.10.1). proposed: waiting for a person.
# drafted: a person made it a site change draft (change_id). dismissed: a person said no.
# stale: a newer run of the proposals replaced it.
LINK_STATUSES = ("proposed", "drafted", "dismissed", "stale")
LINK_OPEN = ("proposed", "drafted")
# Links proposed to one new page at most, open at once.
MAX_LINKS_PER_PAGE = 5


class SiteLinkProposal(IdMixin, TimestampMixin, Base):
    """A link to a new page, published and verified, from another page of the same site
    (backlog 6.10.1): the source page as the CMS returned it when proposed, the anchor text
    found verbatim in its text and the terms the two pages share. Code finds it from the
    pages' titles, headings and descriptions; a person makes it a site change draft (an
    update of the source page), which is checked, reviewed and published like any other."""

    __tablename__ = "site_link_proposal"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
        ),
        CheckConstraint(_in("status", LINK_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("number >= 0 AND score >= 0", name="counts_valid"),
        CheckConstraint(
            "(status = 'drafted') = (change_id IS NOT NULL)", name="drafted_has_change"
        ),
        CheckConstraint(
            "status NOT IN ('drafted', 'dismissed')"
            " OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="decided_has_person",
        ),
        UniqueConstraint("site_change_id", "number"),
        # One open proposal per new page and source page.
        Index(
            "uq_site_link_proposal_open",
            "site_change_id",
            "source_path",
            unique=True,
            postgresql_where=text(_in("status", LINK_OPEN)),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    # The new page the link points to (a published change of kind new), and the proposal's
    # number among that page's proposals (0, 1, ...; never reused).
    site_change_id: Mapped[UUID]
    number: Mapped[int] = mapped_column(Integer)
    # The page that would carry the link, as the CMS returned it when proposed.
    source_ref: Mapped[str] = mapped_column(String(200))
    source_kind: Mapped[str] = mapped_column(String(40))
    source_path: Mapped[str] = mapped_column(String(2000))
    source_title: Mapped[str] = mapped_column(String(300))
    source_version: Mapped[str] = mapped_column(String(200))
    # The words of the source page's text that become the link, exactly as written there,
    # and the text around them.
    anchor_text: Mapped[str] = mapped_column(String(200))
    context: Mapped[str] = mapped_column(String(400))
    # The link's address: the new page's path on the site.
    href: Mapped[str] = mapped_column(String(2000))
    # Terms the two pages' titles, headings and descriptions share; the score counts them.
    shared_terms: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list)
    score: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="proposed")
    # Who asked for this run of proposals; none when they were made as the page went live.
    asked_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    change_id: Mapped[UUID | None]
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(500))
    data_realm: Mapped[str] = mapped_column(String(10))


class SiteAudit(IdMixin, Base):
    """A technical audit of a site from one finished read of it (backlog 6.3.3): what the
    read's pages showed, how many issues it found and how many earlier ones it found gone.
    One per site and read."""

    __tablename__ = "site_audit"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_read_id"],
            [
                "research_site_read.organization_id",
                "research_site_read.brand_id",
                "research_site_read.id",
            ],
        ),
        UniqueConstraint("site_id", "site_read_id"),
        CheckConstraint(
            "pages_audited >= 0 AND pages_unread >= 0 AND found >= 0 AND opened >= 0"
            " AND fixed >= 0",
            name="counts_valid",
        ),
        Index("ix_site_audit_site", "site_id", "read_finished_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    site_read_id: Mapped[UUID]
    # When the read finished: audits are ordered by it, and an older read never closes
    # what a newer one found.
    read_finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Pages whose HTML was checked, and pages of the read with no HTML to check (refused,
    # failed, or without readable text).
    pages_audited: Mapped[int] = mapped_column(Integer)
    pages_unread: Mapped[int] = mapped_column(Integer)
    sitemap_read: Mapped[bool]
    found: Mapped[int] = mapped_column(Integer)
    opened: Mapped[int] = mapped_column(Integer)
    fixed: Mapped[int] = mapped_column(Integer)
    # Kinds with more issues than are kept; open ones of these kinds are not closed.
    truncated: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SiteAuditIssue(IdMixin, Base):
    """One problem a technical audit found on a page of a site (backlog 6.3.3). It stays
    open while later audits find it again, and is fixed once an audit reads the page (or,
    for the site's sitemap, the site) and no longer finds it. Never deleted; fixes are made
    as site changes."""

    __tablename__ = "site_audit_issue"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "first_audit_id"],
            ["site_audit.organization_id", "site_audit.brand_id", "site_audit.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "last_audit_id"],
            ["site_audit.organization_id", "site_audit.brand_id", "site_audit.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "fixed_audit_id"],
            ["site_audit.organization_id", "site_audit.brand_id", "site_audit.id"],
        ),
        CheckConstraint(_in("kind", ISSUE_KINDS), name="kind_valid"),
        CheckConstraint(_in("severity", SEVERITIES), name="severity_valid"),
        CheckConstraint(_in("status", ISSUE_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status = 'fixed') = (fixed_audit_id IS NOT NULL AND fixed_at IS NOT NULL)",
            name="fixed_names_audit",
        ),
        # One open issue per site and key (kind, page and what it points to).
        Index(
            "uq_site_audit_issue_open",
            "site_id",
            "key",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index("ix_site_audit_issue_site", "site_id", "status"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10))
    # The page it is on (the address a read fetched) and what it points to, if anything:
    # a broken link's target, a redirect's destination, a canonical, an unlisted page.
    url: Mapped[str] = mapped_column(String(2000))
    subject: Mapped[str | None] = mapped_column(String(2000))
    detail: Mapped[str] = mapped_column(String(500))
    # A SHA-256 of kind, url and subject.
    key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="open")
    first_audit_id: Mapped[UUID]
    last_audit_id: Mapped[UUID]
    fixed_audit_id: Mapped[UUID | None]
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


SEO_STATUSES = ("requested", "analysing", "answered", "failed")
OPEN_SEO = ("requested", "analysing")
MAX_SEO_PAGES = 10


class SeoSuggestion(IdMixin, TimestampMixin, Base):
    """A person's request for the SEO strategist (backlog 6.3.4). What the agent is given is
    kept as asked (``request``: the pages' fields as the CMS returned them and the evidence
    about them), and so is its answer: each proposal becomes a site change draft only when a
    person accepts it (``mos.website.seo``), and is checked, reviewed and published like any
    other change."""

    __tablename__ = "seo_suggestion"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", SEO_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL", name="answered_has_run"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_has_reason"),
        CheckConstraint(f"pages BETWEEN 1 AND {MAX_SEO_PAGES}", name="pages_range"),
        Index("ix_seo_suggestion_site", "site_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # The agent's input (agents.contracts.SeoRequest) as it was when the person asked.
    request: Mapped[dict[str, Any]] = mapped_column(JSONB)
    pages: Mapped[int] = mapped_column(Integer)
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    gaps: Mapped[list[str]] = mapped_column(JSONB, default=list)
    confidence: Mapped[str | None] = mapped_column(String(6))
    # The agent's proposals, each with "status" (pending, accepted, rejected), "warnings"
    # (flags of its checks, for the person who decides) and, once a person decided,
    # "change_id", "decided_by", "decided_at" and "note".
    proposals: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    reason: Mapped[str | None] = mapped_column(String(1000))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))


class TrendPage(IdMixin, TimestampMixin, Base):
    """A page made for a trend opportunity (backlog 6.9.2): the calendar entry that plans it
    as a ``website/blog_post`` and the site it is for. Its stage is read from the rows it
    leads to (brief, master content, adaptation, site change), never stored, so it cannot
    drift from them (``mos.website.trend_flow``). One per opportunity."""

    __tablename__ = "trend_page"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "opportunity_id"],
            [
                "content_opportunity.organization_id",
                "content_opportunity.brand_id",
                "content_opportunity.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        UniqueConstraint("opportunity_id"),
        UniqueConstraint("calendar_entry_id"),
        Index("ix_trend_page_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    opportunity_id: Mapped[UUID]
    site_id: Mapped[UUID]
    calendar_entry_id: Mapped[UUID]
    started_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10))
