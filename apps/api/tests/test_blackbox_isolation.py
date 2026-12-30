"""Black-box tenant isolation suite (backlog 9.6.1, TESTING_STRATEGY.md §4).

Drives the public API as a pen tester would: two organizations, A and B, each with an
owner's valid token. Every route in the app's OpenAPI document is called with A's token
and B's ids, so a new route is covered as soon as it is mounted:

* ``foreign_org``: B's organization, brand and resource ids;
* ``foreign_brand``: A's organization with B's brand and resource ids;
* ``foreign_resource``: A's organization and brand with B's resource ids.

Each answer must be 403, 404 or 422 (401 on the platform admin API, whose audience an
organization token does not have), no answer may carry any of B's ids or B's marker text,
and B's rows (every tenant table) must be byte for byte the same after the sweep. Every
GET in A's own scope is also scanned for B's ids.

B is seeded through the API as its owner would (``SEED``), with request bodies built from
the OpenAPI schemas. A path id is resolved through ``RESOURCE_TABLES`` to a row of B in
that table; an id kind the seed cannot create is listed in ``UNSEEDED`` with the reason
(probed with an unknown id instead). A route whose id kind is in neither fails the suite,
and so does a stale ``UNSEEDED`` entry.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import text

import mos.registry  # noqa: F401 (every model, so the tenant tables are known)
from mos.ads.models import AdReview
from mos.alerts import service as alerts
from mos.core.config import Settings
from mos.core.db import Base, OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative.models import PromptRefinement
from mos.iam.auth import TokenVerifier
from mos.main import create_app
from mos.research.models import BrandScan, ResearchSiteRead
from tests.conftest import DbHandles
from tests.helpers import (
    KEY,
    ScriptedScanner,
    SwitchableEmbedder,
    auth,
    make_client,
    new_sub,
    user_id_of,
)
from tests.test_ad_campaigns import body as ad_body
from tests.test_ad_campaigns import draft as ad_draft
from tests.test_ad_campaigns import ready as ad_ready
from tests.test_api_measurement import obs, upload
from tests.test_api_measurement import source as data_source
from tests.test_brand_safety import by as lookalike_thread
from tests.test_calendar import team
from tests.test_channel_adaptations import adapt, approved_master, stored_image
from tests.test_commerce_ingest import Shop
from tests.test_community import published as giveaway_post
from tests.test_community_external import approve as approve_reply
from tests.test_community_external import connect as connect_community
from tests.test_community_external import drafted as community_draft
from tests.test_community_external import found as found_threads
from tests.test_community_mentions import watched as watch_source
from tests.test_creative_fatigue import TIRING, snapshots
from tests.test_creative_fatigue import send as send_snapshots
from tests.test_email_campaigns import campaign as email_campaign
from tests.test_email_campaigns import email_adaptation
from tests.test_experiments import body as experiment_body
from tests.test_giveaways import body as giveaway_body
from tests.test_giveaways import comment as giveaway_comments
from tests.test_metric_anomalies import SPIKE as ANOMALY_DAY
from tests.test_metric_anomalies import history as anomaly_history
from tests.test_page_refreshes import page_rows
from tests.test_publications import approved_adaptation, connect, schedule
from tests.test_query_pages import query_page_rows
from tests.test_quizzes import quiz as quiz_body
from tests.test_scheduled_tasks import WEEKLY_REPORT
from tests.test_search_query_reports import synced as search_rows
from tests.test_site_changes import page_at
from tests.test_site_publishing import site_at
from tests.test_trends import weeks as trend_weeks
from tests.test_video_plans import posted as video_post
from tests.test_whatsapp_templates import broadcast as wa_broadcast
from tests.test_whatsapp_templates import submit as submit_template

API = "/api/v1"
MARKER = "zz-tenant-b-only"
TENANT_TABLES = sorted(t.name for t in Base.metadata.sorted_tables if "organization_id" in t.c)

# An id path parameter resolves to a row of B in this table. The key is the path text
# just before the parameter (its last one or two segments); the longest key that matches
# wins, so ``research/sources/`` and ``measurement/sources/`` stay apart.
RESOURCE_TABLES: dict[str, str] = {
    "tenants/": "organization",
    "orgs/": "organization",
    "brands/": "brand",
    # One private chat, named by any message in it (mos.community.messages.chat).
    "inbox/chats/": "community_comment",
    # One erased customer, named by its erase record (mos.community.erasure_proofs).
    "customer-erasures/": "audit_event",
    "ad-campaigns/": "ad_campaign",
    "ad-decisions/": "ad_decision",
    "alerts/": "alert",
    "assistant/conversations/": "assistant_conversation",
    "results-reports/": "results_report",
    "season-events/": "season_event",
    "draft-notes/": "draft_note",
    "scheduled-tasks/": "scheduled_task",
    "video-jobs/": "video_job",
    "video-projects/": "video_project",
    "presenters/": "presenter",
    "clip-sources/": "clip_source",
    "clips/": "mined_clip",
    "photo-posts/": "photo_post",
    "prompt-refinements/": "prompt_refinement",
    "auto-posts/": "auto_post",
    "inspirations/": "inspiration",
    "assistant/messages/": "assistant_message",
    "adaptation-productions/": "adaptation_production",
    "adaptations/": "channel_adaptation",
    "analyses/": "experiment_analysis",
    "executions/": "agent_execution",
    "approvals/": "approval",
    "asset-versions/": "asset_version",
    "assets/": "creative_asset",
    "audiences/": "audience_segment",
    "briefs/": "content_brief",
    "budgets/": "budget",
    "calendar-entries/": "calendar_entry",
    "calendar-proposals/": "calendar_change_proposal",
    "campaigns/": "campaign",
    "claims/": "approved_claim",
    "brand-mentions/": "brand_mention",
    "fan-photos/": "fan_photo",
    "comment-triages/": "community_triage",
    "comments/": "community_comment",
    "community-sources/": "community_source",
    "reviews/": "review",
    "praise/": "praise_quote",
    "review-replies/": "review_reply",
    "listing-updates/": "listing_update",
    "competitor-watches/": "competitor_watch",
    "ai-search-questions/": "ai_search_question",
    "ai-search-checks/": "ai_search_check",
    "map-grid-checks/": "map_grid_check",
    "map-grid-points/": "map_grid_point",
    "voc-themes/": "voc_theme",
    "competitor-changes/": "competitor_change",
    "community-drafts/": "community_draft",
    "community-threads/": "community_thread",
    "external-replies/": "community_external_reply",
    "competitors/": "competitor",
    "creator-outreach/": "creator_outreach",
    "creators/": "creator",
    "radar-accounts/": "radar_account",
    "radar-sparks/": "radar_video",
    "radar-hooks/": "radar_hook",
    "contacts/": "contact",
    "leads/": "contact",
    "lead-hunter/leads/": "lead",
    "lead-hunter/bookings/": "lead_booking",
    "crm-syncs/": "crm_sync",
    "ad-account-details/": "ad_account_detail",
    "customer-groups/snapshots/": "customer_group_snapshot",
    "referral-programmes/": "referral_programme",
    "payment-links/": "payment_link",
    "payments/": "payment_link_payment",
    "tracked-links/": "tracked_link",
    "share-packs/": "share_pack",
    "quizzes/": "quiz",
    "giveaways/": "giveaway",
    "picks/": "giveaway_pick",
    "checkouts/": "checkout",
    "budget-scenarios/": "budget_scenario",
    "weekly-reviews/": "marketing_review",
    "translations/": "content_translation",
    "safety-alerts/": "safety_alert",
    "video-plans/": "video_plan",
    "content-productions/": "content_production",
    "email-campaigns/": "email_campaign",
    "exports/": "data_export",
    "experiments/": "experiment",
    "facts/proposals/": "verified_business_fact",
    "guidelines/proposals/": "guideline_section_version",
    "sign-ins/": "integration_sign_in",
    "integrations/": "integration_account",
    "ingestion-keys/": "vault_secret",
    "invitations/": "invitation",
    "documents/": "knowledge_document",
    "learnings/": "learning_record",
    "markets/": "market",
    "master-content/": "master_content",
    "members/": "membership",
    "calculations/": "metric_calculation",
    "search-query-reports/": "search_query_report",
    "search-terms/": "search_term",
    "measurement/sources/": "data_source",
    "sync-runs/": "sync_run",
    "suppressions/": "suppression",
    "month-kits/": "month_kit",
    "monthly-plans/": "monthly_plan",
    "objectives/": "business_objective",
    "optimization-decisions/": "optimization_decision",
    "opportunities/": "content_opportunity",
    "opportunity-suggestions/": "opportunity_suggestion",
    "page-refreshes/": "page_refresh_signal",
    "page-tests/": "page_test",
    "query-pages/": "query_page_signal",
    "pauses/": "pause_switch",
    "autonomy/": "autonomy_setting",
    "products/": "product",
    "publications/": "publication",
    "replies/": "community_reply",
    "reports/": "saved_report",
    "roles/": "custom_role",
    "captures/": "research_capture",
    "findings/": "research_finding",
    "profile-drafts/": "research_profile_draft",
    "questions/": "research_question",
    "site-reads/": "research_site_read",
    "brand-scans/": "brand_scan",
    "research/sources/": "research_source",
    "sites/": "site",
    "changes/": "site_change",
    "seo-suggestions/": "seo_suggestion",
    "ad-reviews/": "ad_review",
    "zones/": "site_zone",
    "spend-checks/": "spend_check",
    "anomalies/": "metric_anomaly",
    "fatigue/": "creative_fatigue",
    "strategies/": "marketing_strategy",
    "trends/": "trend_signal",
    "whatsapp-broadcasts/": "whatsapp_broadcast",
    "whatsapp-templates/": "whatsapp_template",
    "workflows/": "workflow_instance",
}

# Id kinds the API seed cannot create without a running workflow engine, a connected
# platform or an agent run. Their routes are still called with B's organization and
# brand (``foreign_org``, ``foreign_brand``) and with an unknown id; only the
# ``foreign_resource`` probe with a real row of B is missing. Keep this list short: the
# suite fails when it grows past ``MAX_UNSEEDED`` or when an entry is seeded after all.
UNSEEDED: dict[str, str] = {
    "adaptation_production": "started by the producer agent's run (Temporal workflow)",
    "approval": "made when the Action Gateway holds an action for a person",
    "calendar_change_proposal": "proposed by the planning agent",
    "mined_clip": "cut from an uploaded long video by the ClipMine workflow",
    "integration_sign_in": "an OAuth sign-in with the provider's authorization server",
    "research_profile_draft": "written once a site read has finished (workflow)",
    "search_query_report": "needs Search Console query rows from a sync",
    "seo_suggestion": "needs a site on a connected CMS account with page reads",
    "site_change": "needs a site on a connected CMS account with page reads",
    "spend_check": "written by the SpendCheck workflow",
    "whatsapp_broadcast": "needs a template the platform approved (a twin sync)",
    "workflow_instance": "started by the workflow engine",
}
MAX_UNSEEDED = 15

# Path parameters that are not ids: a natural key inside A's own scope.
NATURAL_KEYS: dict[str, str] = {
    "index": "0",
    "key": "founded_year",
    "section": "tone_of_voice",
    "version": "1",
    "period": "month",
    "currency": "INR",
    "ref": "home",
    "agent_id": "d10.data_analyst",
    "video_id": "academy-goals-and-funnel",
    "item": "goals-and-funnel",
    "lesson_id": "goals-and-funnel",
    "kpi": "impressions",
    "format_id": "reel",
    "kind": "comments",
    "platform": "instagram",
}

# Routes outside any organization: nothing in the path names a tenant.
UNSCOPED = {
    "GET /healthz",
    "GET /readyz",
    "GET /api/v1/me",
    # The person's own name (mos.iam.service.set_own_name): their own row, no tenant data.
    "PATCH /api/v1/me",
    # The person's own two-step sign-in (mos.iam.two_step): their factors, no tenant data.
    "GET /api/v1/me/two-step",
    "POST /api/v1/me/two-step/reset",
    # Company sign-in (mos.iam.company_sign_in): where a work email signs in, before sign-in.
    "POST /api/v1/sign-in/company",
    # The person's own second-step methods and codes (mos.iam.second_step): row-level
    # security keeps them to their own person; tests/test_second_step.py checks it.
    "GET /api/v1/me/second-step",
    "POST /api/v1/me/second-step/phone",
    "POST /api/v1/me/second-step/phone/verify",
    "DELETE /api/v1/me/second-step/phone/{channel}",
    "GET /api/v1/sign-in/second-step",
    "POST /api/v1/sign-in/second-step/start",
    "POST /api/v1/sign-in/second-step/verify",
    "POST /api/v1/sign-in/second-step/phone",
    "POST /api/v1/sign-in/second-step/phone/verify",
    "POST /api/v1/orgs",
    "POST /api/v1/invitations/accept",
    "POST /api/v1/invitations/preview",
    "GET /api/v1/unsubscribe/{token}",
    "POST /api/v1/unsubscribe/{token}",
    "POST /api/v1/unsubscribe/{token}/resubscribe",
    # A lead's booking page (mos.api.booking_routes): its signed token names the
    # organization and the lead; tests/test_lead_booking.py checks it stays in its own.
    "GET /api/v1/book/{token}",
    "POST /api/v1/book/{token}",
    "GET /api/v1/pay/{token}",
    "POST /api/v1/pay/{token}/opened",
    "GET /api/v1/pay/{token}/qr",
    "POST /api/v1/pay/hooks/razorpay/{token}",
    # Meta's webhook (mos.api.meta_webhook_routes): one address for every account, signed
    # by Meta; the organization comes from the account the notice names
    # (tests/test_meta_webhooks.py checks each gets only its own).
    "GET /api/v1/hooks/meta",
    "POST /api/v1/hooks/meta",
    "POST /api/v1/pay/go/{token}",
    "POST /api/v1/pay/short/{code}",
    "GET /api/v1/pay/links/{token}",
    # A quiz's public page (mos.quizzes): its signed token names the organization and the quiz.
    "GET /api/v1/pay/quiz/{token}",
    "POST /api/v1/pay/quiz/{token}/answers",
    "GET /api/v1/pay/quiz/{token}/answers/{answer_token}",
    "POST /api/v1/pay/quiz/{token}/details",
    # A giveaway's public record (mos.giveaways): its signed token names the giveaway.
    "GET /api/v1/pay/draw/{token}",
    # A brand's wall of love (mos.praise): allowed quotes only; the token names the brand.
    "GET /api/v1/pay/love/{token}",
    "GET /admin/v1/tenants",
    "GET /admin/v1/plans",
    "POST /admin/v1/plans",
    # Operator only: the price list customers pick from (mos.plans.price_list), no tenant data.
    "GET /admin/v1/price-list",
    # Operator only (admin-audience tokens); tested in tests/test_platform_events.py.
    "GET /admin/v1/events",
    "POST /admin/v1/events/{event_id}/redeliver",
    # Operator only as well; tested in tests/test_admin_videos.py.
    "GET /admin/v1/guide-videos",
    "GET /admin/v1/guide-videos/{video_id}/{language}/{shape}",
}

OK_DENIALS = {403, 404, 422}
# The signed orders API (backlog 7.6.1) takes no sign-in token, only a brand's signature:
# any token alone, A's included, is a 401.
SIGNED_ONLY = "/api/v1/ingest/"

# GETs whose id is a filter over A's own rows rather than a resource: an id A does not
# have gives 200 and an empty list, never B's rows.
FILTERS = {
    "GET /api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/site-changes",
}
PARAM = re.compile(r"\{([a-z_]+)\}")
UUID_TEXT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


# --- the route table, from the OpenAPI document ------------------------------------------


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    operation: Mapping[str, Any] = field(compare=False, hash=False, repr=False)

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def params(self) -> list[str]:
        return PARAM.findall(self.path)

    def id_params(self) -> list[str]:
        """Path parameters typed as UUIDs (org and brand included)."""
        found = []
        for p in self.operation.get("parameters", []):
            if p.get("in") == "path" and _schema_format(p.get("schema", {})) == "uuid":
                found.append(p["name"])
        return [p for p in self.params if p in found]

    def resource_params(self) -> list[str]:
        return [p for p in self.id_params() if p not in {"org_id", "brand_id"}]


def _schema_format(schema: Mapping[str, Any]) -> str | None:
    if "format" in schema:
        return str(schema["format"])
    for alt in schema.get("anyOf", []):
        if alt.get("format"):
            return str(alt["format"])
    return None


def openapi() -> dict[str, Any]:
    verifier = TokenVerifier(
        issuer="https://idp.test", audience="mos-api", key_resolver=lambda _t: KEY.public_key()
    )
    spec: dict[str, Any] = create_app(Settings(environment="ci"), {}, verifier=verifier).openapi()
    return spec


def routes_of(spec: Mapping[str, Any]) -> list[Route]:
    return sorted(
        (
            Route(method.upper(), path, op)
            for path, ops in spec["paths"].items()
            for method, op in ops.items()
        ),
        key=lambda r: (r.path, r.method),
    )


def table_for(route: Route, param: str) -> str | None:
    before = route.path[: route.path.index("{" + param + "}")]
    matches = [k for k in RESOURCE_TABLES if before.endswith(k)]
    return RESOURCE_TABLES[max(matches, key=len)] if matches else None


def unmapped(routes: Iterable[Route]) -> list[str]:
    """Routes the suite cannot place: no tenant in the path and not ``UNSCOPED``, or an
    id parameter with no table in ``RESOURCE_TABLES``."""
    problems = []
    for r in routes:
        if r.key in UNSCOPED:
            continue
        if "org_id" not in r.params:
            problems.append(f"{r.key}: no organization in the path and not in UNSCOPED")
        for p in r.id_params():
            if table_for(r, p) is None:
                problems.append(f"{r.key}: id parameter {{{p}}} has no RESOURCE_TABLES entry")
        for p in r.params:
            if p not in r.id_params() and p not in NATURAL_KEYS:
                problems.append(f"{r.key}: parameter {{{p}}} is neither an id nor in NATURAL_KEYS")
    return problems


# --- request bodies from the schemas -----------------------------------------------------


class BodyMaker:
    """A small, deterministic instance of a JSON schema: required properties only, the
    first choice of every enum, union and ``oneOf``, the smallest valid size. UUID fields
    named like a resource get one of the tenant's own ids (``ids``) so references cross
    tenants on purpose."""

    def __init__(self, spec: Mapping[str, Any], ids: Mapping[str, str]) -> None:
        self.components = spec.get("components", {}).get("schemas", {})
        self.ids = ids

    def make(self, schema: Mapping[str, Any], name: str = "", depth: int = 0) -> Any:
        if depth > 12:
            return None
        if "$ref" in schema:
            return self.make(self.components[schema["$ref"].rsplit("/", 1)[1]], name, depth + 1)
        if "const" in schema:
            return schema["const"]
        if "enum" in schema:
            return schema["enum"][0]
        if "default" in schema and schema["default"] is not None:
            return schema["default"]
        for union in ("anyOf", "oneOf"):
            if union in schema:
                options = [s for s in schema[union] if s.get("type") != "null"]
                return self.make(options[0], name, depth + 1) if options else None
        if "allOf" in schema:
            return self.make(schema["allOf"][0], name, depth + 1)
        kind = schema.get("type")
        if kind == "object" or "properties" in schema:
            props = schema.get("properties", {})
            return {
                k: self.make(v, k, depth + 1)
                for k, v in props.items()
                if k in schema.get("required", [])
            }
        if kind == "array":
            item = schema.get("items", {})
            return [
                self.make(item, name, depth + 1) for _ in range(max(schema.get("minItems", 0), 1))
            ]
        if kind == "string":
            return self._string(schema, name)
        if kind == "integer":
            return max(int(schema.get("minimum", 1)), int(schema.get("exclusiveMinimum", 0)) + 1)
        if kind == "number":
            return max(
                float(schema.get("minimum", 1)), float(schema.get("exclusiveMinimum", 0)) + 1
            )
        if kind == "boolean":
            return False
        return None

    def _string(self, schema: Mapping[str, Any], name: str) -> str:
        fmt = schema.get("format")
        today = datetime.now(UTC).date() + timedelta(days=7)
        if "end" in name or name.startswith("last") or name.endswith("_to"):
            today += timedelta(days=30)
        if fmt == "uuid":
            return self.ids.get(name) or self.ids.get(name.removesuffix("s")) or str(uuid4())
        if fmt == "date-time":
            return datetime.combine(today, datetime.min.time(), UTC).isoformat()
        if fmt == "date":
            return today.isoformat()
        if fmt == "time":
            return "09:00:00"
        if fmt == "email" or name.endswith("email"):
            return "b@example.test"
        if fmt == "uri" or name.endswith("url"):
            return "https://example.test/"
        if name in {"currency"}:
            return "INR"
        if name in {"timezone"}:
            return "Asia/Kolkata"
        if name in {"language", "default_language"}:
            return "en"
        size = max(int(schema.get("minLength", 1)), 12)
        value = f"{MARKER} {name}".ljust(size, "x")
        value = value[: int(schema["maxLength"])] if "maxLength" in schema else value
        if "pattern" in schema:
            tries = [f"{MARKER}-{name}", MARKER.replace("-", "_"), "IN", "INR", "#112233", "x"]
            return next((t for t in tries if re.fullmatch(schema["pattern"], t)), value)
        return value


def body_for(route: Route, maker: BodyMaker) -> tuple[str | None, Any]:
    content = route.operation.get("requestBody", {}).get("content", {})
    if "application/json" in content:
        return "json", maker.make(content["application/json"].get("schema", {}))
    if "text/csv" in content:
        return "csv", f"name\n{MARKER}\n"
    return None, None


# --- the two tenants ---------------------------------------------------------------------


@dataclass
class Tenant:
    sub: str
    org_id: str
    brand_id: str

    @property
    def headers(self) -> dict[str, str]:
        return auth(self.sub, mfa=True)


async def make_tenant(client: AsyncClient, name: str) -> Tenant:
    sub = new_sub()
    h = auth(sub, mfa=True)
    resp = await client.post(f"{API}/orgs", json={"name": name, "brand_name": name}, headers=h)
    assert resp.status_code == 201, resp.text
    org_id = resp.json()["id"]
    brands = (await client.get(f"{API}/orgs/{org_id}/brands", headers=h)).json()
    return Tenant(sub, org_id, brands[0]["id"])


async def rows_of(db: DbHandles, org_id: str) -> dict[str, list[str]]:
    """Every id of the organization, per tenant table (``organization`` included)."""
    found: dict[str, list[str]] = {}
    async with db.owner_engine.connect() as conn:
        found["organization"] = [org_id]
        for table in TENANT_TABLES:
            if "id" not in Base.metadata.tables[table].c:
                continue
            ids = await conn.execute(
                text(f"SELECT id::text FROM {table} WHERE organization_id = :o ORDER BY id"),  # noqa: S608
                {"o": org_id},
            )
            found[table] = list(ids.scalars())
    return found


async def snapshot(db: DbHandles, org_id: str) -> dict[str, str]:
    """A digest of every row of the organization, per tenant table."""
    digests: dict[str, str] = {}
    async with db.owner_engine.connect() as conn:
        for table in [*TENANT_TABLES, "organization"]:
            column = "id" if table == "organization" else "organization_id"
            digest = await conn.scalar(
                text(
                    f"SELECT count(*)::text || ':' || coalesce(md5(string_agg(t::text, '|' "  # noqa: S608
                    f"ORDER BY t::text)), '') FROM {table} t WHERE t.{column} = :o"
                ),
                {"o": org_id},
            )
            digests[table] = str(digest)
    return digests


# --- seeding B through its own API ------------------------------------------------------

OPPORTUNITY_FACTORS = (
    "audience_fit",
    "demand_signal",
    "effort",
    "evidence_strength",
    "objective_alignment",
    "risk",
)

# Fields laid over the schema-built body when B seeds itself, where the schema alone does
# not describe a valid request (cross-field rules, registry keys, real addresses). Keyed
# by method and the path after the brand (or organization).
SEED: dict[str, dict[str, Any]] = {
    "POST /calendar-entries": {
        "kpi_key": "engaged_sessions",
        "channel": "instagram",
        "format": "carousel",
        "planned_local": "2027-01-05T10:00:00",
    },
    "POST /community-sources": {"platform": "reddit", "realm": "demo", "place": "travel"},
    # A month inside the seeded goal's dates (2027), apart from the monthly plans' month.
    "POST /month-kits": {"month": "2027-06-01"},
    "POST /competitor-watches": {
        "kind": "ad_link",
        "target": "https://www.facebook.com/ads/library/?id=1",
        "realm": "demo",
    },
    "POST /voc-themes": {"name": "Price", "terms": ["price"]},
    "POST /experiments": {
        "kpi_key": "ctr",
        "baseline": "5",
        "minimum_detectable_effect": "1",
        "evidence_refs": ["kpi:ctr"],
    },
    "PUT /experiments/{experiment_id}": {
        "kpi_key": "ctr",
        "baseline": "5",
        "minimum_detectable_effect": "1",
        "evidence_refs": ["kpi:ctr"],
    },
    "POST /ad-account-details": {"platform": "meta_ads", "account_ref": "1234567890"},
    "POST /contacts": {"email": "b-contact@example.test"},
    "POST /season-events": {"name": "b-sale", "kind": "sale", "starts_on": "2027-06-01"},
    "POST /season-events/starter": {"list": "india_holidays_2027"},
    "PUT /facts/{key}": {"value": 2006, "source_ref": "example.test"},
    "POST /facts/{key}/proposals": {"value": 2007, "source_ref": "example.test"},
    "POST /integrations": {"platform": "simulated_social"},
    "POST /knowledge/documents": {"filename": "b.txt", "content_type": "text/plain"},
    "POST /measurement/calculations": {"kpi": "engaged_sessions"},
    "PUT /opportunity-weights": {"raw": dict.fromkeys(OPPORTUNITY_FACTORS, 1)},
    "POST /reports": {
        "brand_id": None,
        "kpis": [{"key": "engaged_sessions", "version": 1}],
        "channels": [],
        "granularity": "total",
        "range_kind": "rolling",
        "period_start": None,
        "period_end": None,
        "rolling_days": 28,
        "context": {},
    },
    "POST /research/findings": {"evidence_grade": "C"},
    "POST /roles": {"name": "B reviewers", "permissions": ["org.read", "brand.read"]},
    "POST /research/site-reads": {"domain": "example.test", "confirm": True},
    "POST /research/sources": {
        "publisher": "Example Research",
        "retrieved_at": "2026-01-01T00:00:00+00:00",
    },
    "POST /sites/{site_id}/zones": {"kind": "path", "pattern": "/offers/**"},
    "POST /sites": {"base_url": "https://example.test"},
    "POST /creators": {"platform": "instagram", "handle": "b_creator", "realm": "demo"},
    "POST /radar-accounts": {"platform": "instagram", "handle": "b_radar", "realm": "demo"},
    "POST /radar-hooks": {"text": "Tenant B opening line"},
    "POST /fan-photos": {
        "post_url": "https://www.instagram.com/p/b-fan/",
        "author_handle": "b_fan",
    },
    "POST /presenters": {"kind": "ai_made", "name": "B", "description": "a calm woman, thirties"},
    "POST /suppressions": {"address": "b-suppressed@example.test"},
    "POST /clip-sources": {
        "filename": "b-talk.mp4",
        "size_bytes": 1_000_000,
        "rights": True,
        "language": "auto",
    },
    "POST /quizzes": quiz_body(),
    "PUT /quizzes/{quiz_id}": quiz_body(),
}


def seed_key(route: Route) -> str:
    rest = route.path.split("{brand_id}", 1)[-1] if "{brand_id}" in route.path else ""
    return f"{route.method} {rest or route.path.split('{org_id}', 1)[-1]}"


def resolve(
    route: Route, org: Tenant, brand_id: str, resources: Mapping[str, list[str]], random_ids: bool
) -> str | None:
    values: dict[str, str] = {}
    for p in route.params:
        if p == "org_id":
            values[p] = org.org_id
        elif p == "brand_id":
            values[p] = brand_id
        elif p in route.id_params():
            table = table_for(route, p)
            ids = resources.get(table or "", [])
            if ids:
                values[p] = ids[0]
            elif random_ids:
                values[p] = str(uuid4())
            else:
                return None
        else:
            values[p] = NATURAL_KEYS[p]
    path = route.path
    for p, v in values.items():
        path = path.replace("{" + p + "}", v)
    return path


async def call(
    client: AsyncClient,
    route: Route,
    path: str,
    headers: dict[str, str],
    maker: BodyMaker,
    fields: Mapping[str, Any] | None = None,
) -> tuple[Response, str]:
    kind, body = body_for(route, maker)
    if fields and isinstance(body, dict):
        body = {**body, **fields}
    if kind == "csv":
        resp = await client.request(
            route.method, path, content=body, headers={**headers, "content-type": "text/csv"}
        )
        return resp, str(body)
    resp = await client.request(route.method, path, json=body, headers=headers)
    return resp, repr(body)


def ids_by_field(resources: Mapping[str, list[str]], brand_id: str) -> dict[str, str]:
    """Body field name to an id of the tenant, from ``RESOURCE_TABLES``."""
    ids = {"brand_id": brand_id}
    for prefix, table in RESOURCE_TABLES.items():
        if resources.get(table):
            noun = prefix.rstrip("/").rsplit("/", 1)[-1].replace("-", "_").removesuffix("s")
            ids.setdefault(f"{noun}_id", resources[table][0])
            ids.setdefault(f"{table}_id", resources[table][0])
    if resources.get("integration_account"):
        ids.setdefault("account_id", resources["integration_account"][0])
    if resources.get("research_source"):
        ids["source_id"] = resources["research_source"][0]
    return ids


async def learning(test_db: DbHandles, org_id: str) -> None:
    """A proposed learning record of B's launch decision, stored directly: through the API
    it needs an accepted analysis or an evaluated decision (post numbers on a demo
    organization, or a settled twin sync), which ``mos.learnings`` tests walk."""
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO learning_record (id, organization_id, brand_id, source_kind, "
                "ad_decision_id, statement, figures, evidence_refs, classification, "
                "classification_reason, kpi_key, status, created_by_type, data_realm) "
                "SELECT gen_random_uuid(), organization_id, brand_id, 'decision_outcome', id, "
                ":s, '{}'::jsonb, jsonb_build_array('ad_decision:' || id), 'observational', "
                "'seeded', 'cpc', 'proposed', 'system', 'live' FROM ad_decision "
                "WHERE organization_id = :o ORDER BY created_at, id LIMIT 1"
            ),
            {"o": org_id, "s": f"Seeded learning {MARKER}"},
        )


async def seeded_team(client: AsyncClient, test_db: DbHandles, store: S3ObjectStore) -> Tenant:
    """B: an owner, a marketer, an approver and a viewer (so creator and reviewer differ),
    with the content chain the schema cannot walk alone, reusing the module tests' own
    helpers: approved briefs, master content and channel adaptations, a scheduled
    publication, an email campaign, a submitted WhatsApp template, a paid campaign
    draft with its launch decision, a reply approved for a thread in a watched community,
    two weeks of Search Console query rows with the trend signals found in them, two
    windows of page numbers with the page refresh proposals found in them, rows per query
    and page with the competing pages and gaps found in them, a manual sync run, a saved
    results report, a started, analysed experiment and a learning record."""
    t = await team(client, test_db)
    owner_sub = t.subs["owner"]
    master = await approved_master(t)
    drafted = await adapt(t, master, channel="x", format="post", copy={"text": MARKER})
    assert drafted.status_code == 201, drafted.text
    noted = {
        "subject_type": "channel_adaptation",
        "subject_id": drafted.json()["id"],
        "field": "text",
        "kind": "comment",
        "body": MARKER,
    }
    await t.made("marketer", "POST", "/draft-notes", noted)

    social = await connect(t, "simulated_instagram", f"b-ig-{uuid4().hex[:8]}")
    post = await approved_adaptation(t, test_db)
    scheduled = await schedule(t, post, social)
    assert scheduled.status_code == 201, scheduled.text
    languages = {"languages": ["en-IN", "hi-IN"], "main_language": "en-IN"}
    assert (await t.call("marketer", "PUT", "/languages", languages)).status_code == 201
    hindi = {"language": "hi-IN", "copy": {"text": f"{MARKER} पहाड़"}}
    translated = await t.call("marketer", "POST", f"/adaptations/{post['id']}/translations", hindi)
    assert translated.status_code == 201, translated.text
    north = {
        "country": "IN",
        "region": MARKER,
        "places": ["IN-UP"],
        "languages": ["hi-IN"],
        "currency": "INR",
    }
    market = await t.made("owner", "POST", "/markets", north)
    for_market = hindi | {"market_id": market["id"]}
    marketed = await t.call(
        "marketer", "POST", f"/adaptations/{post['id']}/translations", for_market
    )
    assert marketed.status_code == 201, marketed.text
    await t.made("marketer", "POST", "/brand-safety/rules", {"names": ["Tenantbee"]})
    await t.made("marketer", "POST", "/ai-search-questions", {"text": f"{MARKER} best agent"})
    await t.made("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    grid_word = {"keywords": [f"{MARKER} agent"], "size": 3, "spacing_m": 500}
    await t.made("marketer", "PUT", "/map-grid/setup", grid_word)
    await t.made(
        "marketer", "POST", "/map-grid-checks", {"keyword": f"{MARKER} agent", "realm": "demo"}
    )
    safety_source = str((await watch_source(t, "refund"))["id"])
    await lookalike_thread(t, test_db, safety_source, "tenantbee_support")
    assert (await t.call("marketer", "POST", "/brand-safety/scans")).json()["new_alerts"] == 1
    payee = {"upi_id": "tenantbee@okaxis", "payee_name": f"Tenant B {MARKER}"}
    named = await client.put(
        f"{t.base}/payment-payee", json=payee, headers=auth(owner_sub, mfa=True)
    )
    assert named.status_code == 200, named.text
    pay_link = await t.made(
        "marketer", "POST", "/payment-links", {"name": MARKER, "placement": "poster"}
    )
    # Paid after the link was made (a payment from before it is refused).
    paid_at = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    paid = {"amount_minor": 50_000, "paid_at": paid_at, "reference": "TENANTB000001"}
    await t.made("owner", "POST", f"/payment-links/{pay_link['id']}/payments", paid)
    tracked = {"name": MARKER, "placement": "instagram", "url": "https://tenantbee.example/offers"}
    await t.made("marketer", "POST", "/tracked-links", {**tracked, "on_bio": True})
    # A post offered to the team, and one person's own link for it (Team Megaphone).
    offered = {"adaptation_id": post["id"], "url": "https://tenantbee.example/offers"}
    pack = await t.made("marketer", "POST", "/share-packs", {**offered, "title": MARKER})
    await t.made("viewer", "PUT", "/team-sharing/me", {"joined": True})
    await t.made("viewer", "POST", f"/share-packs/{pack['id']}/my-link", None)
    b_quiz = await t.made("marketer", "POST", "/quizzes", quiz_body(title=f"Quiz {MARKER}"))
    await t.made("marketer", "POST", f"/quizzes/{b_quiz['id']}/status", {"status": "live"})
    quiz_page = "/api/v1/pay/quiz/" + b_quiz["url"].rsplit("/", 1)[1]
    answered = await client.post(f"{quiz_page}/answers", json={"answers": ["slow", "fish"]})
    left = await client.post(
        f"{quiz_page}/details",
        json={"answer_token": answered.json()["answer_token"], "email": "b-quiz@example.test"},
    )
    assert left.status_code == 200, left.text
    live_post = await video_post(t, test_db, store)
    await t.made("marketer", "POST", "/video-plans", {"publication_id": live_post["id"]})
    # A giveaway on that post, drawn, so its picks have rows to probe.
    draw_post, draw_ref = await giveaway_post(t, test_db, store, days=0)
    b_giveaway = await t.made(
        "marketer", "POST", "/giveaways", giveaway_body(draw_post, title=f"Giveaway {MARKER}")
    )
    await giveaway_comments(t, test_db, draw_post, draw_ref)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE giveaway SET closes_at = now() - interval '1 minute' WHERE id = :i"),
            {"i": b_giveaway["id"]},
        )
    drawn = await t.made("marketer", "POST", f"/giveaways/{b_giveaway['id']}/draw", None)
    assert drawn["picks"], drawn

    mail = await connect(t, "simulated_email", f"b-email-{uuid4().hex[:8]}")
    await email_campaign(t, await email_adaptation(t, test_db), mail)

    wa = await connect(t, "simulated_whatsapp", f"b-wa-{uuid4().hex[:8]}")
    submitted = await submit_template(t, await wa_broadcast(t, test_db), wa)
    assert submitted.status_code == 201, submitted.text

    # Reviews of an app, read by a sync, with a reply queued to one of them.
    play = await connect(t, "simulated_google_play", f"b-play-{uuid4().hex[:8]}")
    today = datetime.now(UTC).date()
    window = {"resource": "reviews", "window_start": str(today - timedelta(days=7)),
              "window_end": str(today)}  # fmt: skip
    read = await client.post(
        f"{t.base}/integrations/{play['id']}/sync", json=window, headers=auth(t.subs["owner"])
    )
    assert read.status_code == 201, read.text
    assert read.json()["reviews_new"], read.text
    review = (await client.get(f"{t.base}/reviews", headers=auth(t.subs["owner"]))).json()[0]
    replied = await client.post(
        f"{t.base}/reviews/{review['id']}/replies",
        json={"text": MARKER, "idempotency_key": f"b-reply-{uuid4()}"},
        headers=auth(t.subs["owner"]),
    )
    assert replied.status_code == 201, replied.text
    # A good review whose writer said yes, as a quote for the wall of love.
    reviews = (await client.get(f"{t.base}/reviews", headers=auth(t.subs["owner"]))).json()
    good = next(r for r in reviews if r["rating"] >= 4 and len(r["text"]) >= 12)
    quoted = await client.post(
        f"{t.base}/praise",
        json={
            "review_id": good["id"],
            "excerpt": good["text"][:40],
            "name_style": "anonymous",
            "permission_how": "message",
            "permission_note": MARKER,
        },
        headers=auth(t.subs["owner"]),
    )
    assert quoted.status_code == 201, quoted.text

    # An update post asked for on the brand's business listing.
    listing = await connect(t, "simulated_google_business", f"b-gbp-{uuid4().hex[:8]}")
    posted = await client.post(
        f"{t.base}/listing-updates",
        json={
            "integration_account_id": listing["id"],
            "change": {"kind": "update", "summary": MARKER},
            "idempotency_key": f"b-listing-{uuid4()}",
        },
        headers=auth(t.subs["owner"]),
    )
    assert posted.status_code == 201, posted.text

    account, adaptation = await ad_ready(t, test_db)
    drafted_ad = await ad_draft(t, ad_body(account, adaptation))
    assert drafted_ad.status_code == 201, drafted_ad.text
    # A paid media review needs a running campaign and the agent's workflow: its row, as
    # the review would keep it, for the routes that read it.
    reviewer = await user_id_of(client, t.subs["owner"])
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        session.add(
            AdReview(
                organization_id=UUID(t.org),
                brand_id=UUID(t.brand),
                status="requested",
                requested_by=reviewer,
                request={},
                campaigns=1,
                gaps=[],
                dropped=[],
                data_realm="test",
            )
        )
        # A Refine asked on B's text box, waiting for the prompt writer's workflow.
        session.add(
            PromptRefinement(
                organization_id=UUID(t.org),
                brand_id=UUID(t.brand),
                purpose="picture",
                words=MARKER,
                links=[],
                pictures=0,
                videos=0,
                max_length=2000,
                status="requested",
                requested_by=reviewer,
                data_realm="test",
            )
        )
        # A finished read of B's site and its brand scan, as the BrandScan workflow keeps it.
        b_read = ResearchSiteRead(
            organization_id=UUID(t.org),
            brand_id=UUID(t.brand),
            domain="b-site.example",
            max_pages=1,
            status="read",
            requested_by=reviewer,
            finished_at=datetime.now(UTC),
        )
        session.add(b_read)
        await session.flush()
        session.add(
            BrandScan(
                organization_id=UUID(t.org),
                brand_id=UUID(t.brand),
                site_read_id=b_read.id,
                domain="b-site.example",
                status="scanned",
                pages_scanned=1,
                found={"name": {"text": MARKER, "page": "https://b-site.example/"}},
                applied={},
                data_realm="test",
            )
        )

    await connect_community(t, "reddit")
    threads = await found_threads(t)
    approved_reply = await approve_reply(t, await community_draft(t, threads[0]))
    assert approved_reply.status_code == 201, approved_reply.text
    # Search Console query rows exactly as a sync stores them, two weeks with rising and
    # new searches, so B has trend signals (and a source a query report can cite).
    await search_rows(test_db, store, {"org": t.org, "brand": t.brand}, trend_weeks())
    found = await client.post(f"{t.base}/trends/detect", json={}, headers=auth(t.subs["owner"]))
    assert found.status_code == 200, found.text
    assert found.json()["created"], found.text
    # Two windows of Search Console page numbers, so B has page refresh proposals.
    await page_rows(test_db, store, {"org": t.org, "brand": t.brand})
    refreshes = await client.post(
        f"{t.base}/page-refreshes/detect", json={}, headers=auth(t.subs["owner"])
    )
    assert refreshes.status_code == 200, refreshes.text
    assert refreshes.json()["created"], refreshes.text
    # 28 days of rows per query and page, so B has competing pages and gaps.
    await query_page_rows(test_db, store, {"org": t.org, "brand": t.brand})
    overlaps = await client.post(
        f"{t.base}/query-pages/detect", json={}, headers=auth(t.subs["owner"])
    )
    assert overlaps.status_code == 200, overlaps.text
    assert overlaps.json()["created"], overlaps.text

    # A community thread that names the brand, read on a twin, and its unlinked mention.
    brand = await client.get(f"/api/v1/orgs/{t.org}/brands/{t.brand}", headers=auth(owner_sub))
    assert brand.status_code == 200, brand.text
    watched = await t.made(
        "owner",
        "POST",
        "/community-sources",
        {
            "name": "b-mentions",
            "platform": "reddit",
            "realm": "demo",
            "place": "travel",
            "terms": [brand.json()["name"]],
            "rules": {"links_allowed": False, "replies_welcome": True, "ai_replies_allowed": True},
        },
    )
    await t.made("owner", "POST", f"/community-sources/{watched['id']}/discover", {"days": 10})
    mentioned = await t.made("owner", "POST", "/brand-mentions/find", {})
    assert mentioned["new"], mentioned

    # A started experiment of two approved adaptations, analysed once (no post numbers yet).
    other = await approved_adaptation(t, test_db, copy={"text": MARKER})
    arms = [
        {"name": "A", "is_control": True, "adaptation_id": post["id"]},
        {"name": "B", "adaptation_id": other["id"]},
    ]
    experiment = await t.made("owner", "POST", "/experiments", experiment_body(arms))
    started = await t.made("owner", "POST", f"/experiments/{experiment['id']}/start", None)
    assert started["decision"] == "allow", started
    await t.made("owner", "POST", f"/experiments/{experiment['id']}/analyses", None)
    # A landing page test of the /about page of a simulated WordPress site.
    cms_site = await site_at(t, f"b-wp-{uuid4().hex[:8]}")
    about = await page_at(t, cms_site, "/about")
    await t.made(
        "marketer",
        "POST",
        "/page-tests",
        {
            "name": "b-test",
            "hypothesis": MARKER,
            "site_id": cms_site["id"],
            "page_ref": about["ref"],
            "kpi_key": "landing_key_event_rate",
            "baseline": "5",
            "minimum_detectable_effect": "2",
        },
    )
    await learning(test_db, t.org)

    manual = await data_source(client, t.base, t.subs["owner"])
    synced = await upload(client, t.base, t.subs["owner"], manual["id"], [obs("clicks", 10)])
    assert synced.status_code == 201, synced.text
    # Six weeks of steady sessions, then a spike: one metric_anomaly (backlog 8.3.1).
    spike = [*anomaly_history(), obs("sessions", 400, ANOMALY_DAY)]
    unusual = await upload(client, t.base, t.subs["owner"], manual["id"], spike)
    assert unusual.status_code == 201, unusual.text
    # A post built to tire: one creative_fatigue note (backlog 8.3.2).
    tiring = snapshots("blackbox-post", TIRING)
    await send_snapshots(client, t.base, t.subs["owner"], manual["id"], tiring)

    # A results report, saved by running a scheduled report task once now.
    owner = auth(t.subs["owner"])
    task = await client.post(f"{t.base}/scheduled-tasks", json=WEEKLY_REPORT, headers=owner)
    assert task.status_code == 201, task.text
    ran = await client.post(f"{t.base}/scheduled-tasks/{task.json()['id']}/run", headers=owner)
    assert ran.status_code == 201, ran.text
    assert ran.json()["result_ref_type"] == "results_report", ran.text
    # A scored lead sent to a CRM twin.
    hubspot = await connect(t, "simulated_hubspot", f"b-hub-{uuid4().hex[:8]}")
    opt_in = {
        "channel": "email",
        "status": "opted_in",
        "method": "double_opt_in",
        "evidence": "Confirmed by link",
        "notice_version": "privacy-1",
    }
    body = {"email": "b-lead@example.test", "data_realm": "demo", "consent": [opt_in]}
    b_lead = await t.made("owner", "POST", "/contacts", body)
    sync = {"integration_account_id": hubspot["id"], "idempotency_key": f"b-crm-{uuid4()}"}
    await t.made("owner", "POST", "/crm-syncs", sync)
    # The same contact kept as a Lead Hunter lead.
    hunted = await t.made("owner", "POST", "/lead-hunter/leads", {"contact_id": b_lead["id"]})
    # And a call booked with them.
    every_day = {str(d): [["00:00", "23:55"]] for d in range(1, 8)}
    await t.made("owner", "PUT", "/lead-hunter/booking-times", {"taking": True, "hours": every_day})
    link = await t.made("owner", "GET", f"/lead-hunter/leads/{hunted['id']}/booking", None)
    free = (await t.client.get("/api/v1/book/" + link["url"].rsplit("/", 1)[1])).json()["free"]
    call = {"starts_at": free[-1], "name": "B lead", "email": "b-lead@example.test"}
    await t.made("owner", "POST", f"/lead-hunter/leads/{hunted['id']}/bookings", call)
    # An alert for B's owner (as an approval waiting would make one).
    system = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(system, test_db.app_maker) as session:
        await alerts.notify(
            session,
            system,
            users=[await user_id_of(client, t.subs["owner"])],
            kind="summary",
            title=MARKER,
            body=MARKER,
            link_path="/",
            source_key=f"b-alert-{uuid4()}",
        )

    # A started checkout, as the brand's systems send it (signed orders API).
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    checkout_sent = await shop.send(
        await shop.issue(),
        "checkouts",
        {
            "checkouts": [
                {
                    "external_id": "b-checkout",
                    "started_at": "2026-12-10T10:00:00Z",
                    "currency": "INR",
                    "value_minor": 100,
                    "summary": MARKER,
                }
            ]
        },
    )
    assert checkout_sent.status_code == 200, checkout_sent.text
    # A budget planner scenario.
    planned = await t.call(
        "marketer",
        "POST",
        "/budget-scenarios",
        {"name": MARKER, "currency": "INR", "plan": [{"channel": "meta_ads", "amount_minor": 1}]},
    )
    assert planned.status_code == 201, planned.text
    # Last week's marketing review.
    reviewed = await t.call("viewer", "POST", "/weekly-reviews", {})
    assert reviewed.status_code == 201, reviewed.text
    # A post planned for one of B's pictures.
    picture = await stored_image(t, test_db, 1080, 1080)
    photo_post = await t.call(
        "marketer",
        "POST",
        "/photo-posts",
        {
            "asset_version_id": picture,
            "about": MARKER,
            "channel": "instagram",
            "format": "post",
            "objective_id": t.objective,
        },
    )
    assert photo_post.status_code == 201, photo_post.text
    # An inspiration, and a post B's AI team makes for a new entry, covering it.
    inspiration = await t.call(
        "marketer", "POST", "/inspirations", {"kind": "note", "source": "trend", "title": MARKER}
    )
    assert inspiration.status_code == 201, inspiration.text
    planned_entry = await t.call(
        "marketer",
        "POST",
        "/calendar-entries",
        {
            "topic": MARKER,
            "objective_id": t.objective,
            "kpi_key": "engaged_sessions",
            "channel": "instagram",
            "format": "carousel",
            "planned_local": "2027-02-05T10:00:00",
        },
    )
    assert planned_entry.status_code == 201, planned_entry.text
    auto_post = await t.call(
        "marketer",
        "POST",
        "/auto-posts",
        {
            "calendar_entry_id": planned_entry.json()["id"],
            "inspiration_ids": [inspiration.json()["id"]],
        },
    )
    assert auto_post.status_code == 201, auto_post.text
    # A requested video, queued until a worker makes it.
    video = await t.call("owner", "POST", "/assets/videos", {"title": "b-video", "prompt": MARKER})
    assert video.status_code == 202, video.text
    return Tenant(t.subs["owner"], t.org, t.brand)


# --- the suite ---------------------------------------------------------------------------


def test_every_route_is_placed() -> None:
    assert unmapped(routes_of(openapi())) == []


def test_a_new_route_without_a_mapping_fails() -> None:
    spec = openapi()
    widget = {
        "parameters": [
            {"name": "org_id", "in": "path", "schema": {"type": "string", "format": "uuid"}},
            {"name": "widget_id", "in": "path", "schema": {"type": "string", "format": "uuid"}},
        ]
    }
    spec["paths"]["/api/v1/orgs/{org_id}/widgets/{widget_id}"] = {"get": widget}
    spec["paths"]["/api/v1/widgets"] = {"get": {}}
    assert unmapped(routes_of(spec)) == [
        "GET /api/v1/orgs/{org_id}/widgets/{widget_id}: id parameter {widget_id} has no "
        "RESOURCE_TABLES entry",
        "GET /api/v1/widgets: no organization in the path and not in UNSCOPED",
    ]


def test_unseeded_list_stays_small_and_current() -> None:
    assert len(UNSEEDED) <= MAX_UNSEEDED, "seed these instead of growing the list"
    used = {table_for(r, p) for r in routes_of(openapi()) for p in r.resource_params()}
    assert set(UNSEEDED) <= used, f"stale UNSEEDED entries: {set(UNSEEDED) - used}"
    assert set(UNSEEDED) <= set(RESOURCE_TABLES.values())


@pytest.fixture
async def client(
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    scanner: ScriptedScanner,
    embedder: SwitchableEmbedder,
) -> AsyncIterator[AsyncClient]:
    # Live update streams end after a second, so the sweep does not wait on them.
    # One subject calls every route several times in a few seconds; the request limit per
    # subject (tested in test_http_security.py) is off here so it never hides a route.
    settings = Settings(
        environment="ci",
        events_stream_seconds=1,
        events_heartbeat_seconds=1,
        api_rate_limit_per_minute=0,
    )
    async for c in make_client(
        test_db, store=s3_store, scanner=scanner, embedder=embedder, settings=settings
    ):
        yield c


@pytest.mark.integration
async def test_no_route_reads_or_writes_another_tenant(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    spec = openapi()
    routes = routes_of(spec)
    a = await make_tenant(client, "Org A")
    b = await seeded_team(client, test_db, s3_store)

    # Seed B as its owner: every create the schema can describe, until nothing new comes.
    seed_log: list[str] = []
    for _ in range(4):
        before = await rows_of(test_db, b.org_id)
        maker = BodyMaker(spec, ids_by_field(before, b.brand_id))
        for r in routes:
            if r.method not in {"POST", "PUT"} or r.key in UNSCOPED or not _creates(r):
                continue
            path = resolve(r, b, b.brand_id, before, random_ids=False)
            if path is None:
                continue
            try:
                resp, _ = await call(client, r, path, b.headers, maker, SEED.get(seed_key(r)))
            except Exception as exc:  # a body the schema allows but the app refuses
                seed_log.append(f"{r.key}: raised {type(exc).__name__}")
                continue
            if resp.status_code >= 300:
                seed_log.append(f"{r.key}: {resp.status_code} {resp.text[:160]}")
        after = await rows_of(test_db, b.org_id)
        if {k for k, v in after.items() if v} == {k for k, v in before.items() if v}:
            break
    b_rows = await rows_of(test_db, b.org_id)
    seeded = {k for k, v in b_rows.items() if v}
    resource_tables = {table_for(r, p) for r in routes for p in r.resource_params()}
    missing = sorted(t for t in resource_tables if t and t not in seeded and t not in UNSEEDED)
    now_seeded = sorted(t for t in UNSEEDED if t in seeded)
    b_ids = {i for ids in b_rows.values() for i in ids}
    b_digest = await snapshot(test_db, b.org_id)

    a_maker = BodyMaker(spec, ids_by_field(b_rows, b.brand_id))
    failures: list[str] = []

    def check(variant: str, r: Route, path: str, resp: Response, sent: str) -> None:
        signed_only = r.path.startswith(("/admin/", SIGNED_ONLY))
        allowed = {401, *OK_DENIALS} if signed_only else OK_DENIALS
        empty_filter = r.key in FILTERS and variant == "foreign_resource" and resp.text == "[]"
        if resp.status_code not in allowed and not (resp.status_code == 200 and empty_filter):
            failures.append(f"{variant} {r.method} {path}: {resp.status_code} {resp.text[:200]}")
        echoed = set(UUID_TEXT.findall(path)) | set(UUID_TEXT.findall(sent))
        leaked = (set(UUID_TEXT.findall(resp.text)) & b_ids) - echoed
        if leaked or (MARKER in resp.text and MARKER not in sent):
            failures.append(f"{variant} {r.method} {path}: answer carries B's data {leaked}")

    for r in routes:
        if r.key in UNSCOPED:
            continue
        variants = [("foreign_org", b, b.brand_id)]
        if "brand_id" in r.params:
            variants.append(("foreign_brand", a, b.brand_id))
        if r.resource_params():
            variants.append(("foreign_resource", a, a.brand_id))
        for variant, org, brand_id in variants:
            path = resolve(r, org, brand_id, b_rows, random_ids=True)
            assert path is not None
            try:
                resp, sent = await call(client, r, path, a.headers, a_maker, SEED.get(seed_key(r)))
            except Exception as exc:
                failures.append(f"{variant} {r.method} {path}: raised {exc!r:.200}")
                continue
            check(variant, r, path, resp, sent)
        # A's own reads never show B's rows (lists, searches, summaries).
        if r.method == "GET" and not r.resource_params():
            path = resolve(r, a, a.brand_id, {}, random_ids=True)
            assert path is not None
            try:
                resp = await client.get(path, headers=a.headers)
            except Exception as exc:
                failures.append(f"own_scope GET {path}: raised {exc!r:.200}")
                continue
            leaked = set(UUID_TEXT.findall(resp.text)) & b_ids
            if leaked or MARKER in resp.text:
                failures.append(f"own_scope GET {path}: answer carries B's data {leaked}")
            if resp.status_code >= 500:
                failures.append(f"own_scope GET {path}: {resp.status_code} {resp.text[:200]}")

    changed = sorted(t for t, d in (await snapshot(test_db, b.org_id)).items() if b_digest[t] != d)
    assert failures == []
    assert changed == [], f"B's rows changed in {changed}"
    assert missing == [], f"id kinds neither seeded nor in UNSEEDED: {missing}; seed log:\n" + (
        "\n".join(sorted(set(seed_log)))
    )
    assert now_seeded == [], f"seeded now, remove from UNSEEDED: {now_seeded}"


_NOT_CREATES = {
    "accept", "acknowledge", "approve", "archive", "break-glass", "cancel", "complete",
    "connect", "consent", "decision", "deletion", "download", "launch", "pause", "posted",
    "preview", "publish", "reject", "release", "removal-preview", "remove", "rescore",
    "reschedule", "restore", "resume", "retire", "review", "revoke", "rollback", "send",
    "start", "status", "stop", "submit", "suspend", "sync",
}  # fmt: skip


def _creates(route: Route) -> bool:
    last = route.path.rstrip("/").rsplit("/", 1)[-1]
    return last not in _NOT_CREATES and not (route.method == "POST" and last.startswith("{"))
