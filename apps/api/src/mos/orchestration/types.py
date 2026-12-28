"""Workflow and activity inputs and results. Plain Pydantic models: workflow code imports
them, so they must not import anything with side effects."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SyncRequest(BaseModel):
    """Pull one window of one resource from a connected account into measurement."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    brand_id: UUID
    account_id: UUID
    resource: str
    window_start: date
    window_end: date

    @property
    def workflow_id(self) -> str:
        # One run per account, resource and window: starting it again joins the same run.
        return (
            f"integration-sync:{self.account_id}:{self.resource}:"
            f"{self.window_start.isoformat()}:{self.window_end.isoformat()}"
        )


class SyncReport(BaseModel):
    sync_run_id: UUID
    created: bool
    written: int
    unchanged: int


class AgentTaskRequest(BaseModel):
    """Run the agent of one task. Ids only: the input is on the task."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    task_id: UUID
    # A worker that stops heartbeating for this long is taken for dead and the attempt is
    # retried on another worker (tests shorten it).
    heartbeat_seconds: int = Field(default=60, ge=2, le=600)

    @property
    def workflow_id(self) -> str:
        # One run per task at a time; a resumed task starts a new run under the same id.
        return f"agent-task:{self.task_id}"


class AgentTaskReport(BaseModel):
    task_state: str
    task_id: UUID | None = None
    # None when the agent did not run (the task was not in progress, or could not run).
    execution_id: UUID | None = None
    status: str | None = None
    reason: str | None = None


class ReviewRequest(BaseModel):
    """The weekly review of one brand and period, in one data realm."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    brand_id: UUID
    period_start: date
    period_end: date
    realm: Literal["live", "demo"] = "live"
    # Empty: the KPIs the brand's objectives target, else the default set.
    kpi_keys: tuple[str, ...] = ()
    trigger_type: Literal["schedule", "event", "manual", "api"] = "manual"

    @property
    def workflow_id(self) -> str:
        return (
            f"weekly-review:{self.brand_id}:{self.realm}:"
            f"{self.period_start.isoformat()}:{self.period_end.isoformat()}"
        )


class ReviewPlan(BaseModel):
    instance_id: UUID
    analyst_task_id: UUID
    planner_task_id: UUID | None = None
    skipped: list[str] = []


class ReviewReport(BaseModel):
    instance_id: UUID
    workflow_state: str
    analyst: AgentTaskReport
    planner: AgentTaskReport | None = None
    review: AgentTaskReport | None = None
    # The Brand Guardian's verdict on the narrative, when it gave one.
    verdict: str | None = None
    skipped: list[str] = []


APPROVAL_DECIDED = "approval_decided"


class ApprovalWaitRequest(BaseModel):
    """Wait for a person's decision on one approval (``ApprovalWait``)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    approval_id: UUID
    # How often the approval is read again in case a decision's signal was missed.
    recheck_seconds: int = Field(default=900, ge=1, le=86_400)

    @property
    def workflow_id(self) -> str:
        return f"approval:{self.approval_id}"


class ApprovalOutcome(BaseModel):
    approval_id: UUID
    # approved, rejected, expired or void; pending only between checks.
    status: str
    expires_at: datetime


class GraphRequest(BaseModel):
    """Run one workflow instance's agent tasks in dependency order (``TaskGraph``)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    instance_id: UUID
    # Agent tasks running at once in this graph.
    max_parallel: int = Field(default=4, ge=1, le=20)
    # Agent spend on the instance's tasks, in billionths of a US dollar (task_graph.py).
    spend_limit_nanos: int = Field(default=2_000_000_000, ge=0)

    @property
    def workflow_id(self) -> str:
        return f"task-graph:{self.instance_id}"


# Tells a running TaskGraph to read its graph again before it ends (outbox relay).
GRAPH_CHANGED = "graph_changed"
# An organization deletion was cancelled: read its status now.
DELETION_CHANGED = "deletion_changed"


class GraphStep(BaseModel):
    ready: list[UUID] = []
    waiting: int = 0
    cancelled: list[UUID] = []
    spend_nanos: int = 0
    halted: str | None = None


class GraphReport(BaseModel):
    instance_id: UUID
    ran: list[AgentTaskReport] = []
    cancelled: list[UUID] = []
    # Agent tasks still waiting for other work (usually a person's review) when it ended.
    waiting: int = 0
    spend_nanos: int = 0
    halted: str | None = None
    # Most agent tasks that ran at the same time.
    peak_parallel: int = 0


ACCOUNT_CHANGED = "account_changed"


class AccountSyncRequest(BaseModel):
    """Scheduled syncs of one connected account (``AccountSync``), started by the outbox
    relay when the account is connected."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    brand_id: UUID
    account_id: UUID
    # None: the connector's sync interval. Tests shorten it.
    interval_seconds: int | None = Field(default=None, ge=1, le=7 * 86_400)
    # None: ``first_hello_read_seconds``. Tests shorten it.
    fast_interval_seconds: int | None = Field(default=None, ge=1, le=3_600)
    # Rounds before the run continues as new, so its history stays short.
    rounds_per_run: int = Field(default=100, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"account-sync:{self.account_id}"


class SyncPlan(BaseModel):
    # The account's status; syncs stop when ``active`` is False (revoked, never connected).
    status: str
    active: bool
    sync: bool
    resources: list[str] = []
    window_start: date | None = None
    window_end: date | None = None
    interval_seconds: int
    data_source_id: UUID | None = None
    # Read every ``fast_interval_seconds`` over yesterday and today, between rounds: comments
    # while the brand has First Hello on. Empty: nothing between rounds.
    fast_resources: list[str] = []
    fast_interval_seconds: int = 120


class FreshnessOutcome(BaseModel):
    freshness: str
    # The alert sent by this review: stale or resolved.
    alert: str | None = None


class AccountSyncReport(BaseModel):
    rounds: int = 0
    syncs_started: int = 0
    # Reads of fast resources between rounds (comments, while First Hello is on).
    fast_reads: int = 0
    syncs_failed: int = 0
    alerts: list[str] = []
    # Why the syncs stopped (the account's status), or None when the run continued as new.
    ended: str | None = None


class DataExportRequest(BaseModel):
    """Build one organization data export (``DataExport``, backlog 1.7.2)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    export_id: UUID
    # Wait before the first retry of a failed build (doubling; tests shorten it).
    retry_seconds: int = Field(default=30, ge=1, le=3_600)

    @property
    def workflow_id(self) -> str:
        return f"data-export:{self.export_id}"


class DataExportReport(BaseModel):
    export_id: UUID
    # ready or failed.
    status: str
    tables: dict[str, int] = {}


class OrgDeletionRequest(BaseModel):
    """Purge an organization once its deletion is due (``OrgDeletion``, backlog 1.7.2)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    deletion_id: UUID
    # How often the deletion is read again in case a cancellation's signal was missed.
    recheck_seconds: int = Field(default=86_400, ge=1, le=86_400)
    # Wait before the first retry of a failed purge (doubling; tests shorten it).
    retry_seconds: int = Field(default=60, ge=1, le=3_600)

    @property
    def workflow_id(self) -> str:
        return f"org-deletion:{self.deletion_id}"


class OrgDeletionCheck(BaseModel):
    status: str
    purge_after: datetime


class OrgDeletionReport(BaseModel):
    # purged or cancelled.
    status: str
    rows: dict[str, int] = {}
    objects: int = 0


# --- audit chain verification (backlog 1.2.6) ------------------------------------------------

AUDIT_VERIFY_SCHEDULE_ID = "audit-chain-verify"


class AuditChainBreak(BaseModel):
    org_id: UUID
    # The first event whose link or hash does not match.
    first_broken_seq: int | None
    events_checked: int


class AuditVerifyReport(BaseModel):
    organizations: int
    events: int
    broken: list[AuditChainBreak] = []


# --- the end of a deleted organization's retention (DATABASE_SCHEMA.md §5) --------------------

AUDIT_RETENTION_SCHEDULE_ID = "audit-retention"


class RetentionReport(BaseModel):
    # Organizations whose kept records (audit log, deletion requests, tombstone) went.
    organizations: list[UUID] = []
    audit_events: int = 0


class SignInReleaseRequest(BaseModel):
    """Revoke a released platform sign-in's grant and delete it (``SignInRelease``)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    credential_id: UUID
    action_request_id: UUID | None = None
    # Delete it without trying the provider again (after the retries ran out).
    give_up: bool = False
    # While the provider is unavailable: the first wait (doubling, at most 15 minutes) and
    # the attempts before giving up, about an hour by default (tests shorten both).
    retry_seconds: int = Field(default=30, ge=1, le=3_600)
    attempts: int = Field(default=8, ge=1, le=20)

    @property
    def workflow_id(self) -> str:
        return f"sign-in-release:{self.credential_id}"


class SignInReleaseReport(BaseModel):
    outcome: str


class WebCaptureRequest(BaseModel):
    """Read one requested public web page into research (``WebCapture``, backlog 3.1.3)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    capture_id: UUID
    # While the page cannot be reached: the first wait (doubling, at most 10 minutes) and
    # the attempts before it is recorded as failed (tests shorten both).
    retry_seconds: int = Field(default=30, ge=1, le=3_600)
    attempts: int = Field(default=5, ge=1, le=20)

    @property
    def workflow_id(self) -> str:
        return f"web-capture:{self.capture_id}"


class WebCaptureReport(BaseModel):
    capture_id: UUID
    status: str
    reason: str | None = None
    source_id: UUID | None = None


class SiteReadRequest(BaseModel):
    """Read the brand's own website into research (``SiteRead``, backlog 3.2.1)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    site_read_id: UUID
    # As for one page (WebCaptureRequest), for robots.txt, the sitemaps and every page.
    retry_seconds: int = Field(default=30, ge=1, le=3_600)
    attempts: int = Field(default=5, ge=1, le=20)
    # The wait between two pages of the site, so it is read gently (tests use 0).
    pause_seconds: int = Field(default=2, ge=0, le=60)

    @property
    def workflow_id(self) -> str:
        return f"site-read:{self.site_read_id}"


class SiteAuditRequest(BaseModel):
    """Audit the brand's site from a finished read of it (``SiteAudit``, backlog 6.3.3)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    site_read_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"site-audit:{self.site_read_id}"


class SiteAuditReport(BaseModel):
    """The audit made, or None when there was nothing to audit (no active site at the
    read's domain, or a newer read audited already)."""

    site_read_id: UUID
    audit_id: UUID | None = None
    found: int = 0
    opened: int = 0
    fixed: int = 0


class BrandScanRequest(BaseModel):
    """Scan a finished read of the brand's own site for its profile (``BrandScan``,
    backlog 1.4.7)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    site_read_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"brand-scan:{self.site_read_id}"


class BrandScanReport(BaseModel):
    """The scan made, or None when the read was not finished."""

    site_read_id: UUID
    scan_id: UUID | None = None
    status: str | None = None


class SiteReadPlan(BaseModel):
    """The site's pages to read, as captures in reading order."""

    capture_ids: list[UUID]


class SiteReadReport(BaseModel):
    site_read_id: UUID
    status: str
    reason: str | None = None


class ProfileDraftRunRequest(BaseModel):
    """Draft guideline proposals from a site read (``ProfileDraft``, backlog 3.2.1)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    draft_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"profile-draft:{self.draft_id}"


class BusinessDraftRunRequest(BaseModel):
    """Write setup answers from a read of a new business's site (``BusinessDraft``); its
    steps and report have the profile draft's shapes."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    draft_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"business-draft:{self.draft_id}"


class TrendScoutRunRequest(BaseModel):
    """Ask the trend scout what is coming up (``TrendScout``); its steps and report have the
    profile draft's shapes."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    scout_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"trend-scout:{self.scout_id}"


class VideoDirectorRunRequest(BaseModel):
    """Ask the AI director to plan a video (``VideoDirector``); its steps and report have the
    profile draft's shapes."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    project_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"video-director:{self.project_id}"


class RadarReadRequest(BaseModel):
    """Read one live Spark Radar account in the connector worker (``RadarRead``), with the
    brand's own Instagram account. A running read is joined; a finished one may run again."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    account_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"radar-read:{self.account_id}"


class RadarReadReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    read: bool
    problem: str | None = None


class PromptRefinementRunRequest(BaseModel):
    """Have the prompt writer rewrite a person's words (``PromptRefinement``); its steps and
    report have the profile draft's shapes."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    refinement_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"prompt-refinement:{self.refinement_id}"


class ProfileDraftStep(BaseModel):
    """What runs next: the brand profiler's task, or nothing."""

    next: Literal["draft", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class ProfileDraftReport(BaseModel):
    draft_id: UUID
    status: str
    reason: str | None = None


class MonthlyPlanRunRequest(BaseModel):
    """Draft one requested monthly plan (``MonthlyPlan``, backlog 3.4.3)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    plan_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"monthly-plan:{self.plan_id}"


class MonthlyPlanStep(BaseModel):
    """What runs next: the planner's task, the Brand Guardian's task, or nothing."""

    next: Literal["draft", "review", "done"]
    task_id: UUID | None = None
    status: str
    attempts: int = 0
    reason: str | None = None


class MonthlyPlanReport(BaseModel):
    plan_id: UUID
    status: str
    attempts: int
    reason: str | None = None


class MonthKitRunRequest(BaseModel):
    """Draft one requested month kit (``MonthKit``, backlog 3.4.4)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    kit_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"month-kit:{self.kit_id}"


class MonthKitStep(BaseModel):
    """Where the kit stands after a step, and what the workflow runs next: the kit's idea
    request, the strategist's task, or its monthly plan (each None when there is none)."""

    status: str
    suggestion_id: UUID | None = None
    task_id: UUID | None = None
    plan_id: UUID | None = None
    reason: str | None = None


class MonthKitReport(BaseModel):
    kit_id: UUID
    status: str
    reason: str | None = None


class ContentProductionRunRequest(BaseModel):
    """Produce master content for one requested brief (``ContentProduction``, backlog
    4.1.4)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    production_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"content-production:{self.production_id}"


class ContentProductionStep(BaseModel):
    """What runs next: the copywriter's task, the Brand Guardian's task, or nothing."""

    next: Literal["write", "review", "done"]
    task_id: UUID | None = None
    status: str
    cycles: int = 0
    reason: str | None = None


class ContentProductionReport(BaseModel):
    production_id: UUID
    status: str
    cycles: int
    reason: str | None = None


class AdaptationProductionRunRequest(BaseModel):
    """Adapt approved master content to the formats a person asked for
    (``AdaptationProduction``, backlog 4.2.2)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    production_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"adaptation-production:{self.production_id}"


class AdaptationProductionStep(BaseModel):
    """What runs next: the social writer's task, the Brand Guardian's task on one
    adaptation, or nothing."""

    next: Literal["write", "review", "done"]
    task_id: UUID | None = None
    status: str
    cycles: int = 0
    reason: str | None = None


class AdaptationProductionReport(BaseModel):
    production_id: UUID
    status: str
    cycles: int
    reason: str | None = None


class ResearchQuestionRunRequest(BaseModel):
    """Research one question a person asked (``ResearchQuestion``, backlog 3.1.5)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    question_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"research-question:{self.question_id}"


class ResearchQuestionStep(BaseModel):
    """What runs next: the research agent's task, or nothing."""

    next: Literal["research", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class ResearchQuestionReport(BaseModel):
    question_id: UUID
    status: str
    reason: str | None = None


class AssistantTurnRunRequest(BaseModel):
    """Answer one person's message in the assistant (``AssistantTurn``): ids only, the
    message and its conversation are in Postgres."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    # The pending reply.
    message_id: UUID
    heartbeat_seconds: int = Field(default=60, ge=2, le=600)

    @property
    def workflow_id(self) -> str:
        return f"assistant-turn:{self.message_id}"


class AssistantTurnStep(BaseModel):
    """Where the reply stands after a step; ``retry``: the model was unavailable and an
    attempt is left."""

    status: str
    reason: str | None = None
    retry: bool = False


class AssistantTurnReport(BaseModel):
    message_id: UUID
    status: str
    reason: str | None = None


class OpportunitySuggestionRunRequest(BaseModel):
    """Suggest opportunities for one person's request (``OpportunitySuggestion``, 3.3.3)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    suggestion_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"opportunity-suggestion:{self.suggestion_id}"


class OpportunitySuggestionStep(BaseModel):
    """What runs next: the opportunity analyst's task, or nothing."""

    next: Literal["analyse", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class OpportunitySuggestionReport(BaseModel):
    suggestion_id: UUID
    status: str
    reason: str | None = None


class DraftNotesRunRequest(BaseModel):
    """Have the note editor handle one ask's open notes (``DraftNotes``, R.1.3)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    run_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"draft-notes:{self.run_id}"


class DraftNotesStep(BaseModel):
    """What runs next: the note editor's task, or nothing."""

    next: Literal["edit", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class DraftNotesReport(BaseModel):
    run_id: UUID
    status: str
    reason: str | None = None


class QaTeamRunRequest(BaseModel):
    """Have the QA team review one draft version (``QaTeam``, Q.1.3)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    run_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"qa-team:{self.run_id}"


class QaTeamStep(BaseModel):
    """What runs next: a reviewer's task, or nothing."""

    next: Literal["review", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class QaTeamReport(BaseModel):
    run_id: UUID
    status: str
    reason: str | None = None


class TranslationDraftRequest(BaseModel):
    """Have the translator draft one language version (``TranslationDraft``, L.4)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    run_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"translation-draft:{self.run_id}"


class TranslationDraftStep(BaseModel):
    """What runs next: the translator's task, or nothing."""

    next: Literal["translate", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class TranslationDraftReport(BaseModel):
    run_id: UUID
    status: str
    reason: str | None = None


class CommunityTriageRequest(BaseModel):
    """Sort one person's batch of new comments (``CommunityTriage``, 5.6.1 part 2)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    triage_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"community-triage:{self.triage_id}"


class CommunityTriageStep(BaseModel):
    """What runs next: the community manager's task, or nothing."""

    next: Literal["sort", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class CommunityTriageReport(BaseModel):
    triage_id: UUID
    status: str
    reason: str | None = None


class SalesAssistantRequest(BaseModel):
    """Answer one customer message on WhatsApp (``SalesAssistant``, backlog S.1.2)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    answer_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"sales-assistant:{self.answer_id}"


class SalesAssistantStep(BaseModel):
    """What runs next: the sales assistant's task, or nothing."""

    next: Literal["answer", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class SalesAssistantReport(BaseModel):
    answer_id: UUID
    status: str
    reason: str | None = None


class SeoSuggestionRequest(BaseModel):
    """Propose titles and descriptions for a site's pages (``SeoSuggestion``, 6.3.4)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    suggestion_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"seo-suggestion:{self.suggestion_id}"


class SeoSuggestionStep(BaseModel):
    """What runs next: the SEO strategist's task, or nothing."""

    next: Literal["propose", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class SeoSuggestionReport(BaseModel):
    suggestion_id: UUID
    status: str
    reason: str | None = None


class AdReviewRequest(BaseModel):
    """Propose decisions about a brand's running campaigns (``AdReview``, 7.4.4)."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    review_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"ad-review:{self.review_id}"


class AdReviewStep(BaseModel):
    """What runs next: the paid media agent's task, or nothing."""

    next: Literal["propose", "done"]
    task_id: UUID | None = None
    status: str
    reason: str | None = None


class AdReviewReport(BaseModel):
    review_id: UUID
    status: str
    reason: str | None = None


PUBLICATION_CHANGED = "publication_changed"


class PublishRequest(BaseModel):
    """Publish one publication at its time (``Publish``, backlog 5.3.2). Started by the
    outbox relay when a publication is scheduled by API, and signalled when it is
    rescheduled or cancelled."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    publication_id: UUID
    # How often it is read again in case a signal was missed, and while it waits for an
    # approval (tests shorten them).
    recheck_seconds: int = Field(default=3_600, ge=1, le=86_400)
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    # Waits before trying again are the engine's (rate limits, unknown outcomes) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    # Loops before the run continues as new, so its history stays short.
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"publish:{self.publication_id}"


class PublicationState(BaseModel):
    status: str
    scheduled_at: datetime | None = None
    retry_after_seconds: float | None = None
    final: bool = False


class PublishReport(BaseModel):
    status: str
    attempts: int = 0


REPLY_CHANGED = "reply_changed"
CHANGE_CHANGED = "publication_change_changed"


class ReplyRequest(BaseModel):
    """Send one reply to a comment (``Reply``, backlog 5.6.2). Started by the outbox relay
    when a person asks for a reply."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    reply_id: UUID
    # How often it is read again while it waits for an approval (tests shorten it).
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    # Waits before trying again are the engine's (rate limits, unknown outcomes) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"reply:{self.reply_id}"


class ReplyState(BaseModel):
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


class ReplyReport(BaseModel):
    status: str
    attempts: int = 0


CRM_SYNC_CHANGED = "crm_sync_changed"


class CrmSyncRequest(BaseModel):
    """Send one sync of scored leads to a CRM (``CrmSync``, growth backlog EG.5). Started by
    the outbox relay when a person asks for it."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    sync_id: UUID
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"crm-sync:{self.sync_id}"


REVIEW_REPLY_CHANGED = "review_reply_changed"


class ReviewReplyRequest(BaseModel):
    """Send one reply to a review (``ReviewReply``, growth backlog G.2.4). Started by the
    outbox relay when a person asks for a reply."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    reply_id: UUID
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"review-reply:{self.reply_id}"


LISTING_UPDATE_CHANGED = "listing_update_changed"


class ListingUpdateRequest(BaseModel):
    """Send one change to the brand's business listing (``ListingUpdate``: an offer or an
    update post, opening hours, a photo). Started by the outbox relay when a person asks
    for the change."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    update_id: UUID
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"listing-update:{self.update_id}"


class PublicationChangeRequest(BaseModel):
    """Send one change to a published post (``PublicationChange``, backlog 5.3.3). Started
    by the outbox relay when a person asks to edit or delete a post."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    change_id: UUID
    # How often it is read again while it waits for an approval (tests shorten it).
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    # Waits before trying again are the engine's (rate limits, unknown outcomes) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"publication-change:{self.change_id}"


class ChangeState(BaseModel):
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


class ChangeReport(BaseModel):
    status: str
    attempts: int = 0


SITE_CHANGE_CHANGED = "site_change_changed"


class SiteChangeRequest(BaseModel):
    """Publish one site change, or its rollback (``SiteChange``, backlog 6.1.4). Started by
    the outbox relay when a person asks to publish an approved change or to roll one back,
    and when a change that did not verify is rolled back."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    change_id: UUID
    # How often it is read again while it waits for an approval (tests shorten it).
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    # Waits before trying again are the engine's (rate limits, unknown outcomes) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"site-change:{self.change_id}"


EMAIL_CAMPAIGN_CHANGED = "email_campaign_changed"


class EmailCampaignRequest(BaseModel):
    """Send one email campaign in batches (``EmailCampaign``, backlog 6.5.3). Started by the
    outbox relay when a person asks to send a campaign."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    campaign_id: UUID
    # How often it is read again while it waits for an approval (tests shorten it).
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    # Waits before trying again are the engine's (rate limits, pauses) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"email-campaign:{self.campaign_id}"


class EmailTestSendRequest(BaseModel):
    """Send one test of a campaign's email to the person who asked (``EmailTestSend``).
    Started by the outbox relay when the gateway allowed it or wants an approval."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    test_id: UUID
    approval_poll_seconds: int = Field(default=120, ge=1, le=86_400)
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"email-test:{self.test_id}"


WHATSAPP_TEMPLATE_CHANGED = "whatsapp_template_changed"


class WhatsAppTemplateRequest(BaseModel):
    """Submit one WhatsApp message template for Meta's review (``WhatsAppTemplate``,
    backlog 6.6.1). Started by the outbox relay when a person asks to submit one."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    template_id: UUID
    # How often it is read again while it waits for an approval (tests shorten it).
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    # Waits before trying again are the engine's (rate limits, unknown outcomes) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"whatsapp-template:{self.template_id}"


WHATSAPP_BROADCAST_CHANGED = "whatsapp_broadcast_changed"


class WhatsAppBroadcastRequest(BaseModel):
    """Send one WhatsApp broadcast in batches (``WhatsAppBroadcast``, backlog 6.6.2).
    Started by the outbox relay when a person asks to send a broadcast."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    broadcast_id: UUID
    # How often it is read again while it waits for an approval (tests shorten it).
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    # Waits before trying again are the engine's (the messaging limit, rate limits, pauses)
    # times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"whatsapp-broadcast:{self.broadcast_id}"


AD_CAMPAIGN_CHANGED = "ad_campaign_changed"
# A decided approval of a decision's request wakes its AdDecision run.
AD_DECISION_CHANGED = "ad_decision_changed"


class AdCampaignRequest(BaseModel):
    """Launch one paid campaign (``AdCampaign``, backlog 7.4.2). Started by the outbox relay
    when a person asks to launch one."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    campaign_id: UUID
    # Which launch of the campaign (a launch that stopped leaves a draft to launch again).
    launch: int = Field(default=1, ge=1)
    # How often it is read again while it waits for an approval (tests shorten it).
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    # Waits before trying again are the engine's (rate limits, unknown outcomes) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"ad-campaign:{self.campaign_id}:{self.launch}"


class AdDecisionRequest(BaseModel):
    """Run one decision about a running paid campaign (``AdDecision``, backlog 7.4.3): a
    pause or a resume. Started by the outbox relay when a person decides one."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    decision_id: UUID
    approval_poll_seconds: int = Field(default=300, ge=1, le=86_400)
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"ad-decision:{self.decision_id}"


class AdOutcomesRequest(BaseModel):
    """Fill in the observed outcomes of paid campaign decisions on one ad account
    (``AdOutcomes``, backlog 7.4.3), after a sync recorded its spend."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    integration_account_id: UUID
    sync_run_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"ad-outcomes:{self.integration_account_id}:{self.sync_run_id}"


class AdOutcomesReport(BaseModel):
    evaluated: int
    waiting: int
    # Optimization decisions whose ad decision's outcome was copied onto them (8.2.3).
    optimization_evaluated: int = 0


class SpendCheckRequest(BaseModel):
    """Check each day one read of an ad account recorded against what the product's
    reservations allowed (``SpendCheck``, backlog 7.5.1), alerting once per day past the
    organization's threshold."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    integration_account_id: UUID
    sync_run_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"spend-check:{self.integration_account_id}:{self.sync_run_id}"


class SpendCheckReport(BaseModel):
    days: int
    alerted: int
    # Hard budgets this read's spend reached (each starts ``BudgetStop`` through the relay).
    reached: int = 0


class BudgetStopRequest(BaseModel):
    """Pause every active paid campaign under a hard budget its spend reached
    (``BudgetStop``, backlog 7.5.2). Started by the outbox relay on ``ads.budget_reached``."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    stop_id: UUID
    # Waits before trying again are the engine's (rate limits, unknown outcomes) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"budget-stop:{self.stop_id}"


class CampaignPauseRequest(BaseModel):
    """Pause every active paid campaign under a pause on the ad platforms (``CampaignPause``,
    backlog 7.8.1). Started by the outbox relay for a pause that also pauses them."""

    model_config = ConfigDict(frozen=True)
    org_id: UUID
    pause_id: UUID
    # Waits before trying again are the engine's (rate limits, unknown outcomes) times this.
    retry_scale: float = Field(default=1.0, gt=0, le=1.0)
    rounds_per_run: int = Field(default=200, ge=1, le=1000)

    @property
    def workflow_id(self) -> str:
        return f"campaign-pause:{self.pause_id}"


class CampaignPauseRound(BaseModel):
    paused: int
    failed: int
    pending: int
    retry_after_seconds: float | None = None


class CampaignPauseReport(BaseModel):
    # Paused by this pause over every round; failed ones stay active (look in the account).
    paused: int
    failed: int
    rounds: int


# --- scheduled tasks (mos.scheduled_tasks) ----------------------------------------------------

SCHEDULED_TASKS_SCHEDULE_ID = "scheduled-tasks"


class DueOrganizations(BaseModel):
    org_ids: list[UUID] = []


class ClaimedRuns(BaseModel):
    run_ids: list[UUID] = []


class ScheduledRunReport(BaseModel):
    run_id: UUID
    status: str
    reason_code: str | None = None


class ScheduledTasksReport(BaseModel):
    organizations: int = 0
    runs: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0


# --- booking recovery (mos.recovery.sending) ---------------------------------------------------

RECOVERY_SCHEDULE_ID = "booking-recovery"


class RecoveryRound(BaseModel):
    rules: int = 0
    planned: int = 0
    requested: int = 0
    skipped: int = 0
    failed: int = 0
    sent: int = 0
    paused: int = 0
    # Review asks (mos.review_asks.sending), sent by the same customer follow-ups round.
    ask_rules: int = 0
    asks_requested: int = 0
    asks_sent: int = 0
    asks_paused: int = 0


class RecoveryReport(BaseModel):
    organizations: int = 0
    rules: int = 0
    requested: int = 0
    sent: int = 0
    failed_rounds: int = 0


# --- daily order readings for Results (mos.measurement.orders) ------------------------------

ORDER_READINGS_SCHEDULE_ID = "order-readings"


class OrderReadingsRound(BaseModel):
    brands: int = 0
    written: int = 0


class OrderReadingsReport(BaseModel):
    organizations: int = 0
    brands: int = 0
    written: int = 0
    failed_rounds: int = 0


# --- Lead Hunter's scheduled hunt and follow-up alerts (mos.leads.hunter) -------------------

LEAD_HUNTS_SCHEDULE_ID = "lead-hunts"


class LeadHuntsRound(BaseModel):
    brands: int = 0
    found: int = 0
    alerted: int = 0
    # Funnel readings written for Results (mos.measurement.lead_readings).
    readings: int = 0


class LeadHuntsReport(BaseModel):
    organizations: int = 0
    brands: int = 0
    found: int = 0
    alerted: int = 0
    readings: int = 0
    failed_rounds: int = 0
