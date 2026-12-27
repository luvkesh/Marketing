import { isProblem } from "@mos/api-client";

import { API_BAD_ANSWER, API_TIMEOUT, API_UNREACHABLE } from "./api-guard";
import { reasonText } from "./approvals";
import { captureReason } from "./research";
import { STEP_UP_CODE, stepUpMaxAge, stepUpMessage } from "./step-up";

export interface FormState {
  ok?: string;
  error?: string;
  details?: string[];
  /** The API asked for a recent sign-in with a second factor (MFA step-up). */
  stepUp?: { maxAge: number };
  /** A value shown once, to copy now (for example an invitation link). */
  reveal?: { label: string; value: string; hint?: string };
}

/**
 * When a save failed on the way and nobody can tell whether it went through. Pressing again
 * blindly could make it twice, so each says to look first. What was typed stays in the form.
 */
export const MAYBE_SAVED = {
  unreachable:
    "We could not reach the server, so this may or may not have been saved. Check (open the page again in a new tab) before you press it again, so it is not made twice.",
  badAnswer:
    "The server did not answer properly, so this may have been saved. Check (open the page again in a new tab) before you press it again, so it is not made twice.",
  timeout:
    "This is taking too long, and it may still be saved. Check (open the page again in a new tab) before you press it again, so it is not made twice.",
  offline:
    "You seem to be offline, so this may not have been saved. When you are back online, check (open the page again in a new tab) before you press it again. What you typed is still here.",
  unknown:
    "Something went wrong while saving, and we can't tell whether it went through. Check (open the page again in a new tab) before you press it again, so it is not made twice. What you typed is still here.",
} as const;

const MESSAGES: Record<string, string> = {
  library_off: "That free library is not turned on here.",
  library_busy: "That library is busy right now. Try again in a minute.",
  library_unavailable: "That library did not answer. Try again soon.",
  stock_item_not_found: "That file is no longer offered for free use.",
  file_host_refused: "That file is not served by the library itself, so it was not saved.",
  file_unavailable: "The library's file could not be fetched. Try again soon.",
  stock_file_unusable: "The library's file is not a picture, video or sound we can keep.",
  kind_not_offered: "That library does not have this kind of file.",
  query_required: "Write what to look for.",
  validation_failed: "Some fields are not valid.",
  unknown_kpi: "That number is not one the app can track.",
  baseline_required: "Enter a starting point, or say why it is not known.",
  target_not_an_improvement: "The target must be better than the starting point.",
  floor_beyond_target: "The lowest acceptable value must sit between the starting point and the target.",
  currency_required: "Money amounts need a currency, such as INR.",
  weights_must_cover_active_objectives: "Give every active goal a weight.",
  invalid_weights: "At least one needs a weight above zero.",
  forbidden: "Your role does not allow this.",
  photo_not_usable: "Pick a JPEG or PNG picture that has finished its checks.",
  photo_not_licensed: "Add a licence for this picture in your Media library first.",
  photo_too_small: "Google needs photos at least 250 pixels on the short side. Pick a larger one.",
  listing_not_supported: "This account has no Google listing to change.",
  title_required: "Give it a title.",
  asset_archived: "Restore the file before adding a version.",
  licensor_required: "Name who licenses the file.",
  terms_required: "Write the licence's terms.",
  dates_out_of_order: "The licence ends before it starts.",
  no_media_provider: "Image generation is not turned on for this workspace yet.",
  generation_rejected: "The image provider refused this request. Change the description.",
  generation_unavailable: "No image provider could answer. Try again later.",
  over_budget: "The image costs more than the limit for this request.",
  quota_exceeded: "Your organization's AI spending limit is reached.",
  credits_exhausted: "There are not enough credits left for this. See Plan and usage.",
  plan_feature_missing: "Your plan does not include this. See Plan and usage.",
  no_photo_editing: "Studio pictures are not turned on for this workspace yet.",
  photo_unusable: "Start from a checked photo in your Media library, not from a picture made of one.",
  photo_unlicensed: "Say whose photo this is first: record the right to use it in the Media library.",
  no_subject: "We could not find the product in this photo. Try one where it stands out from what is behind it.",
  photo_too_narrow: "This photo is too long and narrow. Use one closer to a square.",
  unreadable_image: "This picture could not be read. Try another photo.",
  colour_required: "Choose the colour for the background.",
  picture_unfit: "This picture does not fit that kind of post. Choose another place, or make it in another shape.",
  about_required: "Say what the picture shows.",
  picture_not_ready: "The picture is still being checked. Try again in a moment.",
  presenter_archived: "This person is no longer used in videos. Choose another.",
  being_made: "Wait until the video is made before changing it.",
  no_video_provider: "Video making is not turned on for this workspace yet.",
  plan_not_ready: "Fix what the checks found in the plan first.",
  already_on_plan: "You are already on that plan.",
  no_voice_provider: "Voice-overs are not turned on for this workspace yet. Remove the lines to say aloud, or try later.",
  music_unusable: "Choose a sound from your Media library that has a current licence.",
  not_a_picture: "Choose one of your pictures.",
  already_decided: "Someone already decided this.",
  human_confirmation_required: "Only a person can confirm this.",
  invalid_fact_key: "Use lowercase words joined by _, for example founded_year.",
  unsupported_type: "That file type is not accepted. Use PDF, Word (.docx), HTML, Markdown or text.",
  file_too_large: "The file is larger than the upload limit.",
  upload_missing: "The file did not reach storage. Try again.",
  invalid_state: "This document has already moved on. Refresh the page.",
  claim_locked: "Only draft or rejected statements can be edited.",
  invalid_transition: "This has already moved on. Refresh the page.",
  evidence_required: "Add evidence, or tick that there is none, before approving.",
  import_invalid: "The file was rejected and nothing was imported.",
  sensitive_attribute: "Customer groups cannot use sensitive personal details such as religion, caste, health or sexuality.",
  conflict: "That clashes with something already saved, such as a name or code in use. Change it, or refresh the page.",
  action_not_allowed: "Your controls (pauses, AI permissions, rules or budgets) did not allow this.",
  paused: "Paused: nothing new starts here until the pause is lifted.",
  approval_requested:
    "Sent for approval: one of your rules asks for a yes, and it waits on Approvals. Once someone approves it, press the same button again to carry it out.",
  requester_cannot_approve: "You asked for this action, so someone else must approve it.",
  other_approver_exists: "Someone else on your team can approve this now, so they decide it.",
  already_on: "You already get this. Change its time or turn it off under Schedules.",
  consent_required: "Tick the box to say yes to WhatsApp messages on this number.",
  no_number: "Save your WhatsApp number first.",
  kind_not_set_up: "This is not set up on this site yet.",
  not_low_risk: "One of the ticked requests involves money or a rule of yours, so it is approved on its own. Untick it and try again.",
  approval_expired: "This request expired. The action needs a new request.",
  approval_void: "This request is no longer valid, because what it would do changed. The action needs a new request.",
  oauth_required: "This platform connects through its own sign-in. Use its sign-in button instead.",
  no_sign_in: "This platform is connected by its account ID, not a sign-in.",
  sign_in_not_configured: "Sign-in for this platform is not set up here.",
  sign_in_not_ready: "Finish signing in before connecting accounts.",
  sign_in_expired: "This sign-in can no longer connect accounts. Sign in again from Connected accounts.",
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
  profile_draft_in_progress: "The AI brand profiler is already drafting proposals for this brand.",
  [STEP_UP_CODE]: stepUpMessage(),
  two_step_unavailable: "Two-step sign-in can't be checked right now. Try again in a minute. Nothing was changed.",
  two_step_not_offered: "Two-step sign-in can't be managed here yet.",
  two_step_not_set_up: "There is no authenticator app to reset yet. Your next sign-in will ask you to set one up.",
  second_step_code_wrong: "That code is wrong or has run out. Check it, or send a new one.",
  second_step_too_many: "Too many codes asked for. Wait ten minutes, then try again.",
  second_step_not_sent: "The code could not be sent just now. Try again in a minute.",
  second_step_last_method: "This is your only way to get sign-in codes. Add another before you remove it.",
  second_step_method_not_offered: "Codes can't be sent that way here yet.",
  second_step_method_not_set_up: "That way of getting codes isn't set up.",
  phone_invalid: "Enter the full mobile number with the country code, starting with +.",
  quota_change_refused: "This limit cannot be changed that way.",
  acknowledgement_required: "Preview the change and confirm what it unlocks first.",
  preview_outdated: "Levels changed since this preview. Preview the change again.",
  workflow_transition_refused: "This run cannot change that way. Refresh the page to see where it stands.",
  concurrent_change: "Someone changed this since the page loaded. Refresh the page and try again.",
  already_member: "This person is already a member.",
  unknown_brand: "A chosen brand is not in this organization.",
  last_owner: "The business must keep at least one Super Admin.",
  cannot_remove_self: "Nobody can remove themselves. Ask someone else who manages the team to remove you.",
  exceeds_own_permissions: "You can only give rights you have yourself.",
  // Inviting, changing or withdrawing for brands the person does not work on (t2-02, t2-03).
  exceeds_own_brands: "You can only do this for the brands you work on. Someone who works on the other brands can.",
  all_brands_required: "This is for the whole business, so only someone who works on every brand can change it.",
  owner_only_permission: "Only Super Admins hold these rights; a role cannot include them.",
  role_name_taken: "Another role already has this name.",
  role_in_use: "Someone still has this role. Give them another role first.",
  role_archived: "Their role was retired. Choose another role for them first.",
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
  deletion_pause: "This organization is set to be deleted, so this pause ends only when the deletion is cancelled.",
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
  objective_not_found: "A chosen goal is not available. Refresh the page.",
  segment_not_found: "A chosen customer group is not available. Refresh the page.",
  finding_not_found: "A chosen finding is not available. Refresh the page.",
  finding_archived: "Archived findings cannot be linked.",
  audience_fit_needs_segment: "Tick the customer groups the fit rating is about.",
  duplicate_link: "Each item can be linked once.",
  too_many_links: "Too many items are linked.",
  opportunity_closed: "Rejected or planned ideas cannot be edited. Reopen it first.",
  reason_required: "Say why.",
  weights_must_cover_factors: "Give every factor a weight.",
  invalid_period: "The end date must come after the start date.",
  address_required: "Give an email address, a phone number or both.",
  contact_exists: "This brand already has a contact with that address.",
  invalid_phone: "Write the phone number with its country code, starting with +.",
  invalid_email: "That does not look like an email address.",
  consent_in_future: "An agreement cannot be dated in the future.",
  theme_exists: "You already count a theme with that name.",
  too_many_points: "That is too many points to draw. Choose weeks or months, or a shorter period.",
  strategy_in_progress: "A version of this period is already being written or reviewed. Work on that one.",
  strategy_not_draft: "Only drafts can be edited. Start the next version instead.",
  creator_cannot_approve: "You wrote this version, so someone else must approve it.",
  person_required: "Only a person can make this decision.",
  note_required: "Add a note saying why.",
  quote_not_found: "Those words are not in this part of the draft. Copy them exactly as written.",
  quote_ambiguous: "Those words appear more than once here. Add a few words around them so it is clear which ones.",
  nothing_changes: "The new words are the same as the old ones.",
  suggestion_incomplete: "Say which words to change.",
  comment_required: "Write your comment.",
  version_closed: "This version is finished, so notes can no longer be added to it.",
  too_many_notes: "There are already 50 open notes here. Settle some first.",
  version_not_draft: "Take this version back to draft first, then put the changes in.",
  quote_gone: "The text has changed since this was suggested, so the words are no longer there. Nothing was changed.",
  not_an_open_suggestion: "This suggestion is already settled. Refresh the page.",
  no_open_notes: "There are no open notes left on this draft.",
  notes_in_progress: "The AI is already working through these notes. Refresh the page in a moment.",
  editor_unavailable: "The AI cannot handle notes yet. Make the changes yourself for now.",
  note_settled: "This note is already settled. Refresh the page.",
  too_many_pillars: "A strategy has at most 8 main themes.",
  duplicate_pillar: "Two main themes have the same name.",
  invalid_pillar_key: "A theme name needs at least one letter.",
  pillar_mix_incomplete: "Give every theme a share, or none of them.",
  pillar_mix_total: "The theme shares must add up to 100%.",
  outside_parent_dates: "A sub-campaign must run inside its parent's dates.",
  children_outside_dates: "Some sub-campaigns would fall outside these dates. Change them first.",
  too_deep: "Campaigns go at most four levels deep.",
  campaign_cycle: "A campaign cannot sit under one of its own sub-campaigns.",
  parent_not_found: "The chosen parent campaign is not available. Refresh the page.",
  parent_finished: "Nothing new can go under a finished campaign.",
  parent_not_active: "Start the parent campaign first.",
  children_running: "Finish or cancel its sub-campaigns first.",
  campaign_finished: "Finished campaigns cannot be edited.",
  post_not_out: "Only a post that went out can be made again.",
  already_planned: "A new post like this one is already planned. Open its brief from this page.",
  day_not_ahead: "Choose a day from tomorrow, and not too far ahead.",
  repeat_start_needed:
    "This campaign starts far ahead, so the same dates next year are more than two years away. Choose the new start day.",
  already_repeated: "This campaign is already repeated from that day. Choose another start day.",
  goal_not_active: "The goal this post served is no longer active. Plan the post from the Calendar with a goal you are working on now.",
  strategy_not_found: "The chosen strategy is not available. Refresh the page.",
  strategy_not_approved: "Only an approved strategy version can be linked.",
  objective_not_active: "Link an active goal.",
  unknown_channel: "That channel is not available.",
  format_not_for_channel: "That format is not available on this channel.",
  campaign_not_found: "The chosen campaign is not available. Refresh the page.",
  outside_campaign_dates: "The day is outside the campaign's dates.",
  pillar_not_in_strategy: "That theme is not in an approved strategy covering this day.",
  opportunity_not_found: "The chosen idea is not available. Refresh the page.",
  opportunity_rejected: "That idea was rejected.",
  entry_cancelled: "Restore the entry as an idea before changing it.",
  proposal_outdated: "The entry changed after the AI suggested this. Reject it; the AI can suggest again.",
  proposal_accepted: "Someone already accepted this suggestion.",
  proposal_rejected: "Someone already rejected this suggestion.",
  proposal_applied: "The AI already made this change.",
  proposal_refused: "The app's safety checks refused this suggestion, so it cannot be accepted.",
  person_or_agent_required: "Only a person or the AI team can change the calendar.",
  range_too_long: "Show at most 400 days at a time.",
  month_passed: "That month has passed. Choose this month or a later one.",
  no_active_objectives: "The AI planner needs at least one active goal. Add one under Goals.",
  plan_in_progress: "A plan for this month is already being drafted. Wait for it to finish.",
  kit_in_progress: "This month is already being planned, or waits for your approval. Open it from the list below.",
  kit_requested: "Your AI team is still drafting this month. Give it a moment.",
  kit_working: "Your AI team is still drafting this month. Give it a moment.",
  kit_applied: "This month is already approved.",
  kit_rejected: "This month plan was rejected. Plan the month again to get a new one.",
  kit_failed: "This month plan did not work. Plan the month again.",
  part_of_month_kit: "This plan is part of a whole-month plan. Approve or reject it there.",
  nothing_to_apply: "No item of this plan can go on the calendar now. Reject it and ask again.",
  plan_applied: "This plan is already on the calendar.",
  plan_rejected: "Someone already rejected this plan.",
  plan_refused: "The app's safety checks refused this plan, so it cannot be approved.",
  plan_failed: "This plan failed, so there is nothing to approve. Ask for the month again.",
  plan_requested: "The AI planner has not drafted this plan yet.",
  plan_drafting: "The AI planner is still drafting this plan.",
  no_sources: "Add or capture a source first: the AI researcher reads only your sources.",
  too_many_questions: "Three questions are already being researched. Wait for one to finish.",
  proposal_has_issues: "This finding has the issue listed on it, so it cannot be accepted.",
  question_closed: "This question is already answered.",
  no_findings: "Record a research finding first: the AI ideas analyst works from your findings.",
  too_many_requests: "Two requests are already being analysed. Wait for one to finish.",
  candidate_has_issues: "This idea rests on a finding that is no longer active, so it cannot be accepted.",
  suggestion_closed: "This request is already answered.",
  finding_required: "An idea the AI suggested must rest on at least one finding.",
  term_exists: "The brand already has this search term.",
  too_many_terms: "A brand has at most 50 search terms. Remove one first.",
  invalid_term: "A search term has 2 to 100 characters.",
  term_archived: "This search term is already removed.",
  no_query_data: "Google search data has no searches for this period. Choose another period or data.",
  ambiguous_sources: "Two sources report the same queries. Choose one source.",
  period_too_long: "A report covers at most 366 days.",
  query_report_required: "The AI keyword analyst reads one cited search report. Cite the report first.",
  brief_not_approved: "The brief is not approved, so content cannot be written or approved for it.",
  content_in_progress: "Another version of this content is being written or checked. Work on that one.",
  production_in_progress: "The AI copywriter is already writing for this brief.",
  claim_not_in_brief: "Content can use only the brief's approved statements.",
  claim_not_usable: "An approved statement is no longer approved, or not valid on the planned day.",
  duplicate_claim: "Each approved statement can be used once.",
  qa_not_passed: "This version has not passed the checks, so it cannot be approved. Run the checks on a new version.",
  master_not_approved: "The main version is no longer approved.",
  assets_unfit: "These pictures do not fit this kind of post, or the right to use one is not recorded.",
  adaptation_in_progress: "Another version for this format is being written or checked. Work on that one.",
  other_brief: "A new version starts from this brief's own content.",
  other_adaptation: "A new version starts from a channel version of the same brief and format.",
  over_format_limit: "This breaks the format's limits. Nothing was cut: change the copy or media.",
  unknown_format: "That format is not available.",
  unknown_field: "This format does not take one of the fields.",
  unknown_mode: "Choose how it was adapted.",
  copy_too_long: "A field is too long to keep.",
  asset_not_usable: "A chosen image is not in the brand's media library, or was archived.",
  too_many_assets: "Too many pictures or videos for one channel version.",
  duplicate_asset: "Each image can be used once.",
  adaptation_not_approved: "Only an approved channel version can go out.",
  already_scheduled: "This channel version is already going out there. Cancel that one first.",
  already_posted: "It is already posted there. Delete that post first, or update it.",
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
  assisted_site: "This site has no connected website tool (CMS), so a person changes its pages there.",
  not_a_cms: "The site's account cannot change pages.",
  zone_exists: "That area is already protected.",
  invalid_zone: "Start the path with /, for example /offers/**.",
  invalid_path: "That is not a path on the site.",
  page_exists: "The site already has a page at that address. Change that page instead.",
  page_not_found: "The CMS no longer has that page. Refresh the page list.",
  nothing_changed: "The draft reads as the page does now. Change something first.",
  kind_not_writable: "Pages of that kind cannot be written from here on this website tool (CMS).",
  field_not_writable: "This website tool (CMS) does not accept one of the fields.",
  change_in_progress: "Another change to this page is on its way. Wait for it to finish.",
  not_a_draft: "Only a draft can be sent for review.",
  not_in_review: "This change is not waiting for review.",
  creator_cannot_review: "You wrote this change, so someone else must approve or reject it.",
  not_approved: "Only an approved change can be published.",
  not_published: "Only a published change can be rolled back.",
  not_rollbackable: "A rollback is not rolled back. Draft the page again instead.",
  page_changed: "The page changed on the site since this was published. Draft the page again instead.",
  not_an_email: "Choose an email version (a newsletter or a campaign email).",
  not_an_email_provider: "Choose an email provider account.",
  email_incomplete: "The email needs a subject and a text.",
  invalid_sender: "The sender is the part before the @, in letters, digits, dots, dashes or underscores.",
  domain_not_ready: "The sending domain needs SPF, DKIM and DMARC before anything is sent.",
  domain_changed: "The account's sending domain changed. Write the campaign again.",
  no_recipients: "Nobody in this audience agrees to email now.",
  too_many_recipients: "A campaign reaches at most 100,000 contacts. Narrow the audience with tags.",
  already_sent: "This campaign was sent already. Write a new one to send again.",
  content_changed: "The email changed since this campaign was written. Write the campaign again.",
  account_not_connected: "The provider account is not connected. Reconnect it under Connected accounts.",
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
  payee_required: "Your Super Admin must first say which UPI ID the business is paid on.",
  invalid_upi_id: "A UPI ID looks like name@bank.",
  invalid_payee_name: "Give the name payers will see: up to 99 characters, with no hidden characters.",
  reference_taken: "A payment with this reference number is already counted.",
  invalid_reference: "A reference number has 6 to 40 letters and digits.",
  amount_mismatch: "This link takes a fixed amount. The payment must be for exactly that amount.",
  invalid_qr_id: "A Razorpay QR code id starts with qr_ and then has letters and digits.",
  qr_taken: "Another link already has this QR code.",
  link_archived: "This link is archived.",
  // The API did not answer properly (lib/api-guard.ts): the save may have gone through.
  [API_UNREACHABLE]: MAYBE_SAVED.unreachable,
  [API_BAD_ANSWER]: MAYBE_SAVED.badAnswer,
  [API_TIMEOUT]: MAYBE_SAVED.timeout,
};

/**
 * The API's own words for a refusal with no message here, as a sentence: its titles are
 * written for logs ("a theme with this name exists"), and a form should not show one bare.
 */
export function sentence(title: string): string {
  const words = title.trim();
  if (!words) return words;
  const first = words.charAt(0).toUpperCase() + words.slice(1);
  return /[.!?…]$/.test(first) ? first : `${first}.`;
}

/** Said when a save reaches a business the person was removed from while the page was open. */
export const NO_LONGER_MEMBER =
  "You no longer have access to this business, so nothing was saved. Ask your Super Admin to invite you again, or open Your businesses to pick another.";

/**
 * The form's own labels for the API's field names, e.g. `{ add: "Tag names" }` when the form
 * sends what was typed in "Tag names" as `add`. A reason that names a field ("add can be at
 * most 40 characters", "ordered_at is in the future") then names the field the person sees.
 */
export type FieldLabels = Readonly<Record<string, string>>;

/**
 * Turns an API problem into a message a person can act on.
 * @param labels the form's labels for the API's field names (see `FieldLabels`); fields not
 * listed are named from the API's name in plain words ("ordered_at" → "Ordered at").
 */
export function problemState(error: unknown, fallback = "That did not work. Try again.", labels?: FieldLabels): FormState {
  // Not the API's own answer (a gateway's page): it may have been saved behind it.
  if (!isProblem(error)) return { error: typeof error === "string" && error.trim() ? MAYBE_SAVED.badAnswer : fallback };
  if (error.code === STEP_UP_CODE) {
    return { error: MESSAGES[STEP_UP_CODE], stepUp: { maxAge: stepUpMaxAge(error.detail) } };
  }
  if (error.code === "percent_out_of_range") return { error: percentMessage(error.detail) };
  // The API answers 404 for a business the caller is not (or no longer) a member of.
  if (error.code === "not_found" && /^organization not found$/i.test(error.title ?? "")) {
    return { error: NO_LONGER_MEMBER };
  }
  return {
    error: MESSAGES[error.code] ?? (error.title ? plainReason(error.title, labels) : fallback),
    details: problemDetails(error.code, error.detail, error.title, labels),
  };
}

/**
 * A target outside 0 to 100% (or -100 to 100% for a difference). The API's title names the
 * number by its registry name ("Conversion rate is a percentage…"), which is not what the
 * picker calls it, so the message does not name it.
 */
function percentMessage(detail: unknown): string {
  const d = detail && typeof detail === "object" && !Array.isArray(detail) ? (detail as Record<string, unknown>) : {};
  const which = { baseline_value: "starting point", target_value: "target", floor_value: "lowest acceptable" }[String(d.field)] ?? "value";
  const low = typeof d.min === "string" && d.min.trim() ? d.min : "0";
  return `This number is a percentage, so the ${which} must be between ${low} and 100.`;
}

/** The API's title for a request its schema refused (the reasons are in the detail). */
const GENERIC_VALIDATION_TITLE = "request validation failed";

/** snake_case names in a reason ("timeframe_end must be after timeframe_start") as words. */
function words(text: string): string {
  return text.replace(/\b([a-z]+(?:_[a-z0-9]+)+)\b/g, (m) => m.replaceAll("_", " ").replace(/ minor\b/, ""));
}

/**
 * API field names in a reason replaced by the form's labels for them: a snake_case name
 * anywhere ("ordered_at"), a one-word name ("text") only where it opens the reason, so
 * ordinary words in it ("the text is too long") stay as they are. Fields the form always
 * calls something else (`FIELD_LABEL`, "account_ref" is the Ad account ID) are named so too.
 */
function labelled(text: string, labels?: FieldLabels): string {
  return text.replace(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)*\b/g, (m, at: number) => {
    if (labels && (m.includes("_") || at === 0) && Object.hasOwn(labels, m)) return labels[m] ?? m;
    return m.includes("_") && Object.hasOwn(FIELD_LABEL, m) ? FIELD_LABEL[m]! : m;
  });
}

/** A service's reasons that read oddly to a person, reworded ("x is in the future"). */
const REWORDED: [RegExp, string][] = [
  [/^(.+) is in the future$/, "$1 can't be in the future"],
  [/^(.+) needs a time zone \(for example [^)]*\)$/, "$1 needs a time zone"],
];

/** A service's own reason as a sentence a person reads, naming fields by the form's labels. */
export function plainReason(text: string, labels?: FieldLabels): string {
  let reason = text.replace(/^Value error, /, "").trim();
  for (const [pattern, say] of REWORDED) reason = reason.replace(pattern, say);
  return sentence(words(labelled(reason, labels)));
}

/**
 * The schema's reasons, which are written for developers ("String should have at least 1
 * character"), in plain words, for the most common checks. Others keep their text.
 */
const PYDANTIC: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^Field required$/, () => "is required"],
  [/^String should have at least 1 character$/, () => "can't be empty"],
  [/^String should have at least (\d+) characters$/, (m) => `needs at least ${m[1]} characters`],
  [/^String should have at most (\d+) characters?$/, (m) => `can be at most ${m[1]} characters long`],
  [/^List should have at least (\d+) items?/, (m) => `needs at least ${m[1]}`],
  [/^List should have at most (\d+) items?/, (m) => `can have at most ${m[1]}`],
  [/^String should match pattern/, () => "is not in the right form"],
  [/^Input should be a valid (decimal|number|integer)/, () => "must be a number"],
  [/^Input should be a finite number/, () => "must be a number"],
  [/^Input should be a valid (date|datetime)/, () => "must be a date"],
  [/^Input should be a valid URL/, () => "must be a web address starting with https://"],
  [/^Input should be a valid UUID/, () => "is not a valid choice"],
  [/^Input should be (greater than or equal to|greater than) (-?[\d.]+)$/, (m) => `must be at least ${m[2]}`],
  [/^Input should be (less than or equal to|less than) (-?[\d.]+)$/, () => "is too large"],
  [/^Decimal input should have no more than \d+ digits? in total$/, () => "is too large"],
  [/^Decimal input should have no more than (\d+) decimal places?$/, (m) => `can have at most ${m[1]} decimals`],
  [/^Input should be /, () => "is not one of the choices"],
  [/^Extra inputs are not permitted$/, () => "is not expected here"],
];

/** Fields whose name, made into words, is not what the form calls them. */
const FIELD_LABEL: Record<string, string> = {
  account_ref: "Ad account ID",
  manager_ref: "Manager account ID",
};

function fieldReason(loc: unknown[], msg: string, labels?: FieldLabels): string {
  const reason = msg.replace(/^Value error, /, "");
  const path = loc.filter((p) => p !== "body" && p !== "query" && p !== "path" && typeof p === "string") as string[];
  const field = path.at(-1);
  if (!field) return plainReason(reason, labels);
  const own = labels?.[field] ?? FIELD_LABEL[field];
  const name = own ?? words(field).replaceAll("_", " ").replace(/ (minor|ids?|ref)$/, "");
  const label = name.charAt(0).toUpperCase() + name.slice(1);
  for (const [pattern, say] of PYDANTIC) {
    const m = reason.match(pattern);
    if (m) return `${label} ${say(m)}.`;
  }
  return `${label}: ${plainReason(reason, labels)}`;
}

/** Per-item reasons the API attaches: field errors, CSV lines, sensitive-attribute findings. */
/** A picture's place in a post ("asset_version_ids[0]" is "Picture 1"), or "Pictures". */
function pictureField(field: string): string {
  const at = /^asset_version_ids\[(\d+)\]$/.exec(field);
  return at ? `Picture ${Number(at[1]) + 1}` : "Pictures";
}

function problemDetails(code: string, detail: unknown, title?: string, labels?: FieldLabels): string[] | undefined {
  if (code === "url_not_allowed" && typeof detail === "string") return [captureReason(detail)];
  // The platform's own reason for refusing a connection (a mistyped ID, a missing setup).
  if (code === "connection_failed" && typeof detail === "string" && detail.trim()) return [plainReason(detail)];
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const d = detail as Record<string, unknown>;
    if ((code === "action_not_allowed" || code === "approval_requested") && Array.isArray(d.reasons)) {
      // In plain words (lib/approvals `reasonText`), never the gateway's developer message.
      return (d.reasons as Record<string, unknown>[]).map((r) => {
        const reason = { code: String(r.code ?? ""), message: String(r.message ?? r.code ?? "") };
        // A rule in a refusal may have stopped it rather than asked for a yes.
        return code === "action_not_allowed" && reason.code.startsWith("rule:")
          ? `One of your rules: ${reason.message}`
          : reasonText(reason);
      });
    }
    if (code === "protected_zone" && d.zone && typeof d.zone === "object") {
      const z = d.zone as Record<string, unknown>;
      // A sentence of its own under the reason, not a label run on after it.
      return [`It covers ${String(z.pattern ?? "")}.`];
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
  const checked = code === "validation_failed" || code === "invalid_params";
  // A check of the service's own: its reason is plain text in the detail or the title.
  if (checked && typeof detail === "string" && detail.trim()) return [plainReason(detail, labels)];
  if (checked && detail == null && title && title !== GENERIC_VALIDATION_TITLE) return [plainReason(title, labels)];
  if (!Array.isArray(detail)) return undefined;
  const items = detail as Record<string, unknown>[];
  if (checked) {
    return items.map((d) => fieldReason((d.loc as unknown[] | undefined) ?? [], String(d.msg ?? ""), labels));
  }
  if (code === "import_invalid") return items.map((d) => `Line ${String(d.line)}: ${String(d.error)}`);
  if (code === "over_format_limit") return items.map((d) => `${String(d.field)}: ${String(d.rule)}`);
  if (code === "assets_unfit") return items.map((d) => `${pictureField(String(d.field))}: ${String(d.rule)}`);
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
