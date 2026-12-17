import { isProblem } from "@mos/api-client";

import { captureReason } from "./research";
import { STEP_UP_CODE, stepUpMaxAge } from "./step-up";

export interface FormState {
  ok?: string;
  error?: string;
  details?: string[];
  /** The API asked for a recent sign-in with a second factor (MFA step-up). */
  stepUp?: { maxAge: number };
  /** A value shown once, to copy now (for example an invitation link). */
  reveal?: { label: string; value: string; hint?: string };
}

const MESSAGES: Record<string, string> = {
  validation_failed: "Some fields are not valid.",
  unknown_kpi: "That KPI is not in the registry.",
  baseline_required: "Enter a baseline, or say why it is unavailable.",
  target_not_an_improvement: "The target must improve on the baseline in the KPI's direction.",
  floor_beyond_target: "The floor must sit between the baseline and the target.",
  currency_required: "Money KPIs need a currency.",
  weights_must_cover_active_objectives: "Weights must cover every active objective.",
  invalid_weights: "At least one needs a weight above zero.",
  forbidden: "Your role does not allow this.",
  title_required: "Give it a title.",
  asset_archived: "Restore the asset before adding a version.",
  licensor_required: "Name who licenses the asset.",
  terms_required: "Write the licence's terms.",
  dates_out_of_order: "The licence ends before it starts.",
  no_media_provider: "Image generation is not set up yet: the provider is still to be chosen.",
  generation_rejected: "The image provider refused this request. Change the description.",
  generation_unavailable: "No image provider could answer. Try again later.",
  over_budget: "The image costs more than the limit for this request.",
  quota_exceeded: "The organization's model spend limit is reached.",
  already_decided: "Someone already decided this.",
  human_confirmation_required: "Only a person can confirm this.",
  invalid_fact_key: "Keys are lower_snake_case, for example founded_year.",
  unsupported_type: "That file type is not accepted. Use PDF, Word (.docx), HTML, Markdown or text.",
  file_too_large: "The file is larger than the upload limit.",
  upload_missing: "The file did not reach storage. Try again.",
  invalid_state: "This document has already moved on. Refresh the page.",
  claim_locked: "Only draft or rejected claims can be edited.",
  invalid_transition: "This has already moved on. Refresh the page.",
  evidence_required: "Add evidence, or tick that there is none, before approving.",
  import_invalid: "The file was rejected and nothing was imported.",
  sensitive_attribute: "Audiences cannot use sensitive personal attributes such as religion, caste, health or sexuality.",
  conflict: "That conflicts with an existing record, for example a SKU already in use.",
  action_not_allowed: "The Action Gateway did not allow this.",
  requester_cannot_approve: "You asked for this action, so someone else must approve it.",
  approval_expired: "This request expired. The action needs a new request.",
  oauth_required: "This platform connects through its own sign-in. Use its sign-in button instead.",
  no_sign_in: "This platform is connected by its account ID, not a sign-in.",
  sign_in_not_configured: "Sign-in for this platform is not set up here.",
  sign_in_not_ready: "Finish signing in before connecting accounts.",
  sign_in_expired: "This sign-in can no longer connect accounts. Sign in again from Integrations.",
  unknown_account: "This sign-in did not list that account.",
  unknown_platform: "That platform is not available.",
  connection_failed: "The platform did not accept the connection.",
  already_revoked: "This account is already disconnected.",
  integration_not_connected: "This account is not connected. Reconnect it first.",
  integration_expired: "The platform says the sign-in expired. Reconnect the account.",
  unknown_resource: "The platform does not offer that data.",
  rate_limited: "The platform asked us to slow down.",
  platform_unavailable: "The platform is not responding. Try again later.",
  sync_refused: "The platform refused this sync.",
  connector_output_invalid: "The platform sent numbers we could not accept, so nothing was stored.",
  invalid_domain: "Write the website as a domain, such as example.com, without a port or user name.",
  confirmation_required: "Confirm that this is the brand's own website.",
  site_read_in_progress: "The website is already being read. Wait for that read to finish.",
  site_read_not_finished: "Wait until the website has been read.",
  no_pages: "No page of the website could be read, so there is nothing to propose from.",
  profile_draft_in_progress: "The brand profiler is already drafting proposals for this brand.",
  [STEP_UP_CODE]: "Confirm it's you with your second factor, then save again. Nothing was changed.",
  quota_change_refused: "This limit cannot be changed that way.",
  acknowledgement_required: "Preview the change and confirm what it unlocks first.",
  preview_outdated: "Levels changed since this preview. Preview the change again.",
  workflow_transition_refused: "This run cannot change that way. Refresh the page to see where it stands.",
  concurrent_change: "Someone changed this since the page loaded. Refresh the page and try again.",
  already_member: "This person is already a member.",
  unknown_brand: "A chosen brand is not in this organization.",
  last_owner: "An organization must keep at least one owner.",
  invitation_accepted: "This invitation has already been used.",
  invitation_revoked: "This invitation was already withdrawn.",
  invitation_expired: "This invitation has expired. Ask for a new link.",
  wrong_account: "This invitation is for another email address. Sign in with that address.",
  export_in_progress: "An export is already being made. Wait for it to finish.",
  export_not_ready: "This export is not ready to download.",
  export_expired: "This export has expired and its file is deleted. Make a new one.",
  confirmation_mismatch: "Type the organization's name exactly as shown to confirm.",
  deletion_scheduled: "A deletion is already scheduled.",
  no_deletion: "No deletion is scheduled.",
  purge_started: "The deletion has started and can no longer be cancelled.",
  organization_suspended: "This organization is suspended by the platform. Nothing can change until it is resumed; contact support.",
  source_needs_origin: "Give the source's link or its publisher.",
  retrieved_in_future: "The date you read it cannot be in the future.",
  document_not_verified: "Only a document that passed its checks can be cited.",
  calculation_unavailable: "An unavailable value is no evidence, so it cannot be cited.",
  finding_needs_source: "Choose at least one source. A finding cannot be saved without one.",
  too_many_sources: "A finding can cite at most 20 sources.",
  duplicate_source: "Each source can be cited once.",
  source_not_found: "A chosen source is not available. Refresh the page.",
  grade_above_sources: "The grade is stronger than the chosen sources support.",
  already_archived: "This finding is already archived.",
  url_not_allowed: "That address cannot be captured.",
  capture_in_progress: "This page is already being captured.",
  no_snapshot: "Only captured web pages have a snapshot.",
  objective_not_found: "A chosen objective is not available. Refresh the page.",
  segment_not_found: "A chosen audience segment is not available. Refresh the page.",
  finding_not_found: "A chosen finding is not available. Refresh the page.",
  finding_archived: "Archived findings cannot be linked.",
  audience_fit_needs_segment: "Tick the audience segments the fit rating is about.",
  duplicate_link: "Each item can be linked once.",
  too_many_links: "Too many items are linked.",
  opportunity_closed: "Rejected or planned opportunities cannot be edited. Reopen it first.",
  reason_required: "Say why.",
  weights_must_cover_factors: "Weights must cover every factor.",
  invalid_period: "The end date must come after the start date.",
  strategy_in_progress: "A version of this period is already being written or reviewed. Work on that one.",
  strategy_not_draft: "Only drafts can be edited. Start the next version instead.",
  creator_cannot_approve: "You wrote this version, so someone else must approve it.",
  person_required: "Only a person can make this decision.",
  note_required: "Add a note saying why.",
  too_many_pillars: "A strategy has at most 8 pillars.",
  duplicate_pillar: "Two pillars have the same name.",
  invalid_pillar_key: "A pillar name needs at least one letter.",
  pillar_mix_incomplete: "Give every pillar a share, or none of them.",
  pillar_mix_total: "The pillar shares must add up to 100%.",
  outside_parent_dates: "A sub-campaign must run inside its parent's dates.",
  children_outside_dates: "Some sub-campaigns would fall outside these dates. Change them first.",
  too_deep: "Campaigns go at most four levels deep.",
  campaign_cycle: "A campaign cannot sit under one of its own sub-campaigns.",
  parent_not_found: "The chosen parent campaign is not available. Refresh the page.",
  parent_finished: "Nothing new can go under a finished campaign.",
  parent_not_active: "Start the parent campaign first.",
  children_running: "Finish or cancel its sub-campaigns first.",
  campaign_finished: "Finished campaigns cannot be edited.",
  strategy_not_found: "The chosen strategy is not available. Refresh the page.",
  strategy_not_approved: "Only an approved strategy version can be linked.",
  objective_not_active: "Link an active objective.",
  unknown_channel: "That channel is not available.",
  format_not_for_channel: "That format is not available on this channel.",
  campaign_not_found: "The chosen campaign is not available. Refresh the page.",
  outside_campaign_dates: "The day is outside the campaign's dates.",
  pillar_not_in_strategy: "That pillar is not in an approved strategy covering this day.",
  opportunity_not_found: "The chosen opportunity is not available. Refresh the page.",
  opportunity_rejected: "That opportunity was rejected.",
  entry_cancelled: "Restore the entry as an idea before changing it.",
  proposal_outdated: "The entry changed after the agent proposed this. Reject it; the agent can propose again.",
  proposal_accepted: "Someone already accepted this proposal.",
  proposal_rejected: "Someone already rejected this proposal.",
  proposal_applied: "The agent already made this change.",
  proposal_refused: "The Action Gateway refused this proposal, so it cannot be accepted.",
  person_or_agent_required: "Only a person or an AI agent run can change the calendar.",
  range_too_long: "Show at most 400 days at a time.",
  month_passed: "That month has passed. Choose this month or a later one.",
  no_active_objectives: "The planner needs at least one active objective. Add one under Objectives.",
  plan_in_progress: "A plan for this month is already being drafted. Wait for it to finish.",
  nothing_to_apply: "No item of this plan can go on the calendar now. Reject it and ask again.",
  plan_applied: "This plan is already on the calendar.",
  plan_rejected: "Someone already rejected this plan.",
  plan_refused: "The Action Gateway refused this plan, so it cannot be approved.",
  plan_failed: "This plan failed, so there is nothing to approve. Ask for the month again.",
  plan_requested: "The planner has not drafted this plan yet.",
  plan_drafting: "The planner is still drafting this plan.",
  no_sources: "Add or capture a source first: the research agent reads only the brand's sources.",
  too_many_questions: "Three questions are already being researched. Wait for one to finish.",
  proposal_has_issues: "This finding has the issue listed on it, so it cannot be accepted.",
  question_closed: "This question is already answered.",
  no_findings: "Record a research finding first: the opportunity analyst works from the brand's findings.",
  too_many_requests: "Two requests are already being analysed. Wait for one to finish.",
  candidate_has_issues: "This candidate rests on a finding that is no longer active, so it cannot be accepted.",
  suggestion_closed: "This request is already answered.",
  finding_required: "An opportunity an agent proposed must rest on at least one finding.",
  term_exists: "The brand already has this search term.",
  too_many_terms: "A brand has at most 50 search terms. Remove one first.",
  invalid_term: "A search term has 2 to 100 characters.",
  term_archived: "This search term is already removed.",
  no_query_data: "There are no Search Console query rows for this period. Choose another period or data.",
  ambiguous_sources: "Two sources report the same queries. Choose one source.",
  period_too_long: "A report covers at most 366 days.",
  query_report_required: "The keyword analyst reads one cited query report. Cite the report first.",
  brief_not_approved: "The brief is not approved, so content cannot be written or approved for it.",
  content_in_progress: "Another version of this content is being written or is in QA. Work on that one.",
  production_in_progress: "The copywriter is already writing for this brief.",
  claim_not_in_brief: "Content can use only the brief's claims.",
  claim_not_usable: "A claim is no longer approved, or not valid on the planned day.",
  duplicate_claim: "Each claim can be used once.",
  qa_not_passed: "This version has not passed QA, so it cannot be approved. Send a new version to QA.",
  master_not_approved: "The master content is no longer approved.",
  adaptation_in_progress: "Another version for this format is being written or is in QA. Work on that one.",
  other_brief: "A new version starts from this brief's own content.",
  other_adaptation: "A new version starts from an adaptation of the same brief and format.",
  over_format_limit: "This breaks the format's limits. Nothing was cut: change the copy or media.",
  unknown_format: "That format is not available.",
  unknown_field: "This format does not take one of the fields.",
  unknown_mode: "Choose how it was adapted.",
  copy_too_long: "A field is too long to keep.",
  asset_not_usable: "A chosen image is not a stored version of one of the brand's active assets.",
  too_many_assets: "Too many media for one adaptation.",
  duplicate_asset: "Each image can be used once.",
  adaptation_not_approved: "Only an approved adaptation can go out.",
  already_scheduled: "This adaptation is already going out there. Cancel that one first.",
  channel_mismatch: "That account is on another channel.",
  realm_mismatch: "Content made on demo data goes only to demo accounts.",
  account_revoked: "That account is no longer connected.",
  scheduled_in_past: "Choose a time that has not passed.",
  scheduled_too_far: "Schedule at most 400 days ahead.",
  not_reschedulable: "This publication can no longer be moved.",
  not_cancellable: "This publication has already gone out, or is going out now.",
  link_not_for_channel: "That is not a link to a post on this channel.",
  not_awaiting_person: "This publication is not waiting to be posted by hand.",
  site_exists: "This site, or this CMS account, already backs an active site.",
  site_archived: "This site is archived.",
  https_required: "The site's address must start with https://.",
  invalid_url: "Write the site's address, such as https://www.example.com.",
  assisted_site: "This site has no CMS account: a person changes its pages in the CMS.",
  not_a_cms: "The site's account cannot change pages.",
  zone_exists: "That zone is already there.",
  invalid_zone: "Write a path such as /offers/** or a kind of resource.",
  invalid_path: "That is not a path on the site.",
  page_exists: "The site already has a page at that address. Change that page instead.",
  page_not_found: "The CMS no longer has that page. Refresh the page list.",
  nothing_changed: "The draft reads as the page does now. Change something first.",
  kind_not_writable: "The product does not write pages of that kind on this CMS.",
  field_not_writable: "This CMS does not take one of the fields from the product.",
  change_in_progress: "Another change to this page is on its way. Wait for it to finish.",
  not_a_draft: "Only a draft can be sent for review.",
  not_in_review: "This change is not waiting for review.",
  creator_cannot_review: "You wrote this change, so someone else must approve or reject it.",
  not_approved: "Only an approved change can be published.",
  not_published: "Only a published change can be rolled back.",
  not_rollbackable: "A rollback is not rolled back. Draft the page again instead.",
  page_changed: "The page changed on the site since this was published. Draft the page again instead.",
  not_an_email: "Choose an email adaptation (a newsletter or a campaign email).",
  not_an_email_provider: "Choose an email provider account.",
  email_incomplete: "The email needs a subject and a text.",
  invalid_sender: "The sender is the part before the @, in letters, digits, dots, dashes or underscores.",
  domain_not_ready: "The sending domain needs SPF, DKIM and DMARC before anything is sent.",
  domain_changed: "The account's sending domain changed. Write the campaign again.",
  no_recipients: "Nobody in this audience agrees to email now.",
  too_many_recipients: "A campaign reaches at most 100,000 contacts. Narrow the audience with tags.",
  already_sent: "This campaign was sent already. Write a new one to send again.",
  content_changed: "The email changed since this campaign was written. Write the campaign again.",
  account_not_connected: "The provider account is not connected. Reconnect it under Integrations.",
  version_conflict: "Someone changed this budget since the page loaded. Refresh the page and try again.",
  budget_retired: "This budget is retired, so it can no longer change.",
  people_only: "Only a person can set budgets.",
  too_many_tasks: "This brand already has 20 active scheduled tasks. Pause or remove one first.",
  invalid_params: "Some of the task's choices are not valid.",
  invalid_timezone: "That time zone is not known. Use a name such as Asia/Kolkata or Europe/London.",
  invalid_schedule: "That schedule is not valid. Check the day and time.",
  unknown_kind: "That kind of task is not available.",
  task_paused: "This task is already paused.",
  task_active: "This task is not paused.",
  task_removed: "This task was removed. Refresh the page.",
  run_exists: "This task is already running. Wait a moment and refresh the page.",
  brand_archived: "This brand is archived, so nothing in it can change.",
};

/** Turns an API problem into a message a person can act on. */
export function problemState(error: unknown, fallback = "That did not work. Try again."): FormState {
  if (!isProblem(error)) return { error: fallback };
  if (error.code === STEP_UP_CODE) {
    return { error: MESSAGES[STEP_UP_CODE], stepUp: { maxAge: stepUpMaxAge(error.detail) } };
  }
  return { error: MESSAGES[error.code] ?? error.title ?? fallback, details: problemDetails(error.code, error.detail) };
}

/** Per-item reasons the API attaches: field errors, CSV lines, sensitive-attribute findings. */
function problemDetails(code: string, detail: unknown): string[] | undefined {
  if (code === "url_not_allowed" && typeof detail === "string") return [captureReason(detail)];
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const d = detail as Record<string, unknown>;
    if (code === "action_not_allowed" && Array.isArray(d.reasons)) {
      return (d.reasons as Record<string, unknown>[]).map((r) => String(r.message ?? r.code ?? ""));
    }
    if (code === "protected_zone" && d.zone && typeof d.zone === "object") {
      const z = d.zone as Record<string, unknown>;
      return [`Protected zone: ${String(z.pattern ?? "")}`];
    }
    if (code === "grade_above_sources" && typeof d.best_allowed === "string") {
      return [`These sources allow grade ${d.best_allowed} at best.`];
    }
    if (code === "rate_limited" && typeof d.retry_after_seconds === "number") {
      const seconds = Math.max(1, Math.ceil(d.retry_after_seconds));
      return [`Try again in ${seconds} second${seconds === 1 ? "" : "s"}.`];
    }
    return undefined;
  }
  if (!Array.isArray(detail)) return undefined;
  const items = detail as Record<string, unknown>[];
  if (code === "validation_failed" || code === "invalid_params") {
    return items.map(
      (d) => `${((d.loc as unknown[] | undefined) ?? []).filter((p) => p !== "body").join(".")}: ${String(d.msg ?? "")}`,
    );
  }
  if (code === "import_invalid") return items.map((d) => `Line ${String(d.line)}: ${String(d.error)}`);
  if (code === "over_format_limit") return items.map((d) => `${String(d.field)}: ${String(d.rule)}`);
  if (code === "inputs_unusable" || code === "inputs_invalid") {
    return items.map((d) => `${String(d.slot)}: ${String(d.rule)}`);
  }
  if (code === "sensitive_attribute") {
    return items.map((d) =>
      d.category === "unknown_attribute"
        ? `${String(d.path)}: not an allowed attribute`
        : `${String(d.path)}: "${String(d.match)}" (${String(d.category).replaceAll("_", " ")})`,
    );
  }
  return undefined;
}

export const text = (form: FormData, key: string): string => String(form.get(key) ?? "").trim();
export const optional = (form: FormData, key: string): string | null => text(form, key) || null;
export const lines = (form: FormData, key: string): string[] =>
  text(form, key)
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
export const csv = (form: FormData, key: string): string[] =>
  text(form, key)
    .split(",")
    .map((l) => l.trim())
    .filter(Boolean);
