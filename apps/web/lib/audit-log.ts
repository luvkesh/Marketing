import { type PauseScope, scopeLabel } from "@/lib/pauses";
import { brandSummary, roleLabel } from "@/lib/team";

/**
 * Activity history in plain words: an audit event's action code ("data_export.requested")
 * as a person reads it ("Data export requested"). The code stays on the row as its title.
 */
const WORDS: Record<string, string> = {
  org: "organization",
  kpi: "KPI",
  mfa: "sign-in code",
  ai: "AI",
  qa: "quality check",
  seo: "search",
  url: "link",
  qr: "QR code",
  crm: "CRM",
  whatsapp: "WhatsApp",
  voc: "customer voice",
  integration: "account",
  publication: "post",
  workflow: "review steps",
  ingested: "read in",
  superseded: "replaced",
  versioned: "saved",
  analysing: "being looked at",
  id: "",
};

/**
 * The part of the app an action belongs to, left out of its label when more words follow:
 * "governance.pause.activated" reads "Paused", not "Governance pause activated".
 */
const AREAS = new Set(["governance", "measurement", "publishing", "creative", "notices", "optimization", "planning"]);

/** Actions named the way the app's screens name them ("Withdraw", not "revoke"). */
const ACTION_LABELS: Record<string, string> = {
  "organization.created": "Business created",
  "organization.updated": "Business settings changed",
  "brand.created": "Brand added",
  "membership.created": "Joined the team",
  "membership.updated": "Team member changed",
  "invitation.created": "Invitation made",
  "invitation.revoked": "Invitation withdrawn",
  "invitation.accepted": "Joined from an invitation",
  "custom_role.created": "Role made",
  "custom_role.updated": "Role changed",
  "custom_role.archived": "Role retired",
  "governance.autonomy.set": "AI autonomy changed",
  "governance.autonomy.removed": "AI permission choice removed",
  "governance.autonomy.demoted": "AI autonomy lowered",
  "governance.pause.activated": "Paused",
  "governance.pause.released": "Pause lifted",
  "governance.break_glass": "Emergency stop",
  "governance.policy.changed": "Rules changed",
  "governance.action.decided": "Checked against your controls",
  "governance.action.executed": "Carried out",
  "governance.action.settled": "Result confirmed",
  "governance.approval.requested": "Approval asked for",
  "governance.approval.approved_together": "Approved together",
  "org.plan_requested": "Plan asked for",
  "org.plan_request_withdrawn": "Plan request taken back",
  "org.plan_request_declined": "Plan request declined",
  "org.plan_set": "Plan changed",
  "org.deletion_scheduled": "Account deletion scheduled",
  "org.deletion_cancelled": "Account deletion cancelled",
  "org.purge_started": "Account deletion started",
  "org.purged": "Account deleted",
  "data_export.requested": "Data export requested",
  "data_export.ready": "Data export ready",
  "data_export.downloaded": "Data export downloaded",
  "data_export.failed": "Data export failed",
  "agent.execution": "AI helper did a task",
  "agent.tool_refused": "AI helper was refused a tool",
  "model.generation": "AI wrote a draft",
  "model.quota_set": "AI usage limit set",
  "media.generation": "AI made a picture or video",
  "asset_version.generation_reused": "Earlier AI picture used again",
  "asset_version.render_reused": "Earlier render used again",
  "media.video_started": "AI video started",
  "outbox.event_redelivered": "Background step sent again",
  "workflow.created": "Review steps started",
  "workflow.driver_claimed": "Review steps picked up",
  "vault.credential_stored": "Sign-in kept safe",
  "vault.credential_destroyed": "Kept sign-in destroyed",
  "vault.secret_issued": "Secret made",
  "vault.secret_revoked": "Secret withdrawn",
  "user.two_step_reset": "Sign-in code reset",
  "user.name_changed": "Name changed",
  "user.second_step_added": "Sign-in code turned on",
  "user.second_step_removed": "Sign-in code turned off",
  "user.second_step_passed": "Confirmed it's them with a sign-in code",
  "user.second_step_locked": "Sign-in code locked after wrong tries",
  "governance.pause.platform_requested": "Ad platforms asked to pause too",
  "integration.revoked": "Account disconnected",
  "integration.sign_in_released": "Sign-in let go",
  "integration.token_pasted": "Access key pasted",
  "measurement.calculation.created": "Number worked out",
  "measurement.search_query_report.created": "Search report made",
  "measurement.search_term.archived": "Search term removed",
  "measurement.source.created": "Data source added",
  "measurement.source.status_changed": "Data source changed",
  "measurement.sync_run.ingested": "Numbers read in",
  "measurement.sync_run.synced": "Numbers synced",
  "measurement.sync_run.unchanged": "Numbers checked, nothing new",
  "community.comments.ingested": "Comments read in",
  "publishing.hero_scores.refreshed": "Best-post scores refreshed",
  "publishing.publication.posted_by_person": "Posted by a person",
  "website.site.indexnow_key_made": "Search engine key made",
  "commerce.demo_seeded": "Demo shop data added",
  "alerts.read_all": "All alerts read",
  "ads.ad.recorded": "Ad recorded",
  "ads.ad.replaced": "Ad replaced",
  "ads.ad_group.recorded": "Ad group recorded",
  "contacts.contact_added": "Contact added",
  "contacts.contact_updated": "Contact changed",
  "contacts.suppressed": "Added to the do-not-contact list",
  "academy.finished": "Academy lesson finished",
  "academy.unfinished": "Academy lesson marked not finished",
  "contacts.consent_recorded": "Consent recorded",
  "contacts.tags_changed": "Tags changed on several contacts",
  "contacts.imported": "Contacts imported",
  "contacts.exported": "Contacts downloaded",
  "commerce.orders_received": "Orders received from your shop",
  "commerce.checkouts_received": "Bookings received from your shop",
  "commerce.refunds_received": "Refunds received from your shop",
  "commerce.imported": "Orders imported",
  "commerce.attribution_setting_changed": "Sales credit setting changed",
  "recovery.checkouts_recovered": "Unfinished bookings finished by an order",
  "recovery.planned": "Booking reminders planned",
  "recovery.send_requested": "Booking reminder asked to send",
  "referrals.matched": "Referral matched to an order",
  "referral_programme.created": "Referral programme made",
  "referral_programme.updated": "Referral programme changed",
  "referral_programme.activated": "Referral programme turned on",
  "referral_programme.ended": "Referral programme ended",
  "referral_code.issued": "Referral code given to a customer",
  "loyalty_programme.saved": "Loyalty programme saved",
  "loyalty_programme.active": "Loyalty programme turned on",
  "loyalty_programme.paused": "Loyalty programme paused",
  "loyalty.accrued": "Points earned from orders",
  "loyalty.adjusted": "Points changed by hand",
  "customer_groups.snapshot_made": "Customer groups worked out",
  "recovery_rule.saved": "Booking reminders changed",
  "recovery_rule.active": "Booking reminders turned on",
  "recovery_rule.paused": "Booking reminders paused",
  "recovery_rule.paused_by_sender":
    "Booking reminders paused: the person who turned them on can no longer send",
  "review_ask_rule.saved": "Review asks changed",
  "review_ask_rule.active": "Review asks turned on",
  "review_ask_rule.paused": "Review asks paused",
  "review_ask_rule.paused_by_sender": "Review asks paused: the person who turned them on can no longer send",
  "review_asks.planned": "Review asks planned for new orders",
  "praise_quote.allowed": "Customer's yes to share their review recorded",
  "praise_quote.changed": "Praise quote changed",
  "praise_quote.withdrawn": "Customer took back their yes to share a review",
  "praise_quote.picture_made": "Praise picture made",
  "review_asks.send_requested": "Review asks asked to send",
  "leads.crm_sync.requested": "Leads sent to the CRM",
  "contacts.suppression_lifted": "Taken off the do-not-contact list",
};

export function auditActionLabel(action: string): string {
  const named = ACTION_LABELS[action];
  if (named) return named;
  const parts = action.split(/[._]/);
  if (parts.length > 1 && AREAS.has(parts[0] ?? "")) parts.shift();
  const words = parts
    .map((w) => WORDS[w] ?? w)
    .filter(Boolean)
    .join(" ");
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : action;
}

/** Who did it, when it was not a person: the AI, an API key (a shop sending orders), the app. */
const ACTORS: Record<string, string> = {
  agent: "AI",
  system: "The app",
  platform: "Platform team",
  api_key: "An API key",
  connector: "A connected account",
};

export const auditActor = (actorType: string): string => ACTORS[actorType] ?? "The app";

/** Who did it, for a person's entry: their name, else their email, else "A former member". */
export function auditPerson(
  actorId: string | null | undefined,
  members: readonly { user_id: string; name: string | null; email: string }[],
): string {
  const m = actorId ? members.find((x) => x.user_id === actorId) : undefined;
  return m ? m.name?.trim() || m.email : "A former member";
}

type Member = { id: string; user_id: string; name: string | null; email: string };
type Event = {
  action: string;
  entity_type: string;
  entity_id: string | null;
  data: Record<string, unknown>;
  about?: Record<string, string> | null;
};

const FIELD_LABELS: Record<string, string> = {
  name: "Name",
  legal_name: "Legal name",
  default_currency: "Default currency",
  country: "Country",
  timezone: "Time zone",
  website: "Website",
};

const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const obj = (v: unknown): Record<string, unknown> =>
  v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
const shown = (v: unknown): string => (v === null || v === undefined || v === "" ? "none" : typeof v === "string" ? v : JSON.stringify(v));
/** A role in words; one of the business's own is named from its id when the page knows it. */
const roleIn =
  (roleName: (id: string) => string | undefined) =>
  (v: unknown, customId?: unknown): string => {
    if (!str(v)) return "no role";
    const name = str(customId) ? roleName(String(customId)) : undefined;
    return roleLabel(String(v), name ?? "one of your own roles");
  };
const planName = (key: unknown): string => {
  const k = str(key) ?? "a plan";
  if (k.startsWith("payg")) return "Pay as you go";
  const bare = k.replace(/_v\d+$/, "");
  return bare.charAt(0).toUpperCase() + bare.slice(1);
};
/** Brands by name ("Main, Second"); ones this page cannot see are counted ("1 other brand"). */
const brandsIn =
  (brandName: (id: string) => string | undefined) =>
  (ids: unknown): string =>
    ids === null ? "all brands" : Array.isArray(ids) ? brandSummary(ids.map(String), brandName) : "";

/**
 * What an entry changed, in one plain sentence from its data ("Default currency INR → USD",
 * "asha@example.com removed from the team"); for an action with no sentence here, the kind
 * name or reason it carries, else nothing (the action already says what it was). `page` is the
 * rest of the page shown, to name a withdrawn invitation from the entry that made it;
 * `brandName` names the brand a pause covered.
 */
export function auditChange(
  e: Event,
  members: readonly Member[],
  page: readonly Event[] = [],
  brandName: (id: string) => string | undefined = () => undefined,
  roleName: (id: string) => string | undefined = () => undefined,
): string {
  // Newer entries keep no address or name of their own; the API adds what they are about
  // as it stands now (`about`). Older entries still carry them in `data`.
  const d = { ...(e.about ?? {}), ...e.data };
  const role = roleIn(roleName);
  const brands = brandsIn(brandName);
  const member = members.find((m) => m.id === e.entity_id);
  const who = member ? member.name?.trim() || member.email : "A former member";
  switch (e.action) {
    case "organization.updated": {
      const before = obj(d.before);
      const after = obj(d.after);
      const lines = Object.keys(after).map(
        (k) => `${FIELD_LABELS[k] ?? auditActionLabel(k)} ${shown(before[k])} → ${shown(after[k])}`,
      );
      if (lines.length > 0) return lines.join("; ");
      break;
    }
    case "membership.created":
      return `${who} joined as ${role(d.role)}`;
    case "membership.updated": {
      const before = obj(d.before);
      const after = obj(d.after);
      if (before.status !== after.status && after.status === "revoked") return `${who} removed from the team`;
      const parts: string[] = [];
      if (before.role !== after.role || before.custom_role_id !== after.custom_role_id) {
        parts.push(`${role(before.role, before.custom_role_id)} → ${role(after.role, after.custom_role_id)}`);
      }
      if (JSON.stringify(before.brand_ids ?? null) !== JSON.stringify(after.brand_ids ?? null)) {
        parts.push(`brands ${brands(before.brand_ids ?? null)} → ${brands(after.brand_ids ?? null)}`);
      }
      // Restored with another role (theirs was retired): the history says that too.
      if (before.status !== after.status && after.status === "active") {
        return `${who} restored to the team${parts.length > 0 ? `: ${parts.join(", ")}` : ""}`;
      }
      return parts.length > 0 ? `${who}: ${parts.join(", ")}` : `${who}: rights saved, nothing changed`;
    }
    case "invitation.created":
      return `${str(d.email) ?? "Someone"} invited as ${role(d.role)}, ${brands(d.brand_ids ?? null)}`;
    case "invitation.revoked": {
      const made = page.find((x) => x.action === "invitation.created" && x.entity_id === e.entity_id);
      const email = made ? str(made.data.email) ?? str(made.about?.email) : str(e.about?.email);
      if (d.replaced === true) return `${email ? `Invitation for ${email}` : "An invitation"} replaced by a newer one`;
      return email ? `Invitation for ${email} withdrawn` : "An invitation withdrawn";
    }
    case "custom_role.created":
      return `Role “${str(d.name) ?? "unnamed"}” made`;
    case "custom_role.updated": {
      const before = obj(d.before);
      const after = obj(d.after);
      if (before.name !== after.name) return `Role “${shown(before.name)}” renamed “${shown(after.name)}”`;
      return `Rights of “${shown(after.name)}” changed`;
    }
    case "governance.autonomy.set":
      return d.previous === null || d.previous === undefined
        ? `Level ${shown(d.level)}`
        : `Level ${shown(d.previous)} → ${shown(d.level)}`;
    case "org.plan_requested": {
      const name = planName(d.plan);
      return name === "Pay as you go" ? `Asked for ${name}` : `Asked for ${name}, paying ${shown(d.billing)}`;
    }
    case "org.plan_request_withdrawn":
      return `Request for ${planName(d.plan)} taken back`;
    case "org.plan_request_declined":
      return `Request for ${planName(d.plan)} declined${str(d.reason) ? `: ${String(d.reason)}` : ""}`;
    case "org.plan_set":
      return `${planName(d.previous)} → ${planName(d.plan)}${str(d.reason) ? `: ${String(d.reason)}` : ""}`;
    case "user.name_changed": {
      const after = d.after && typeof d.after === "object" ? str((d.after as Record<string, unknown>).name) : null;
      return after ? `Now goes by ${after}` : "Name removed";
    }
    case "data_export.failed":
      return str(d.error) ?? "The export could not be made";
    case "brand.created":
    case "organization.created":
      if (str(d.name)) return String(d.name);
      break;
    case "governance.pause.activated":
    case "governance.pause.released": {
      const covered = str(d.scope)
        ? scopeLabel({ scope_type: String(d.scope) as PauseScope, brand_id: str(d.brand_id), scope_key: str(d.key) }, brandName)
        : null;
      const reason = str(d.reason) ? `Reason: ${String(d.reason)}` : null;
      const said = [covered, reason].filter(Boolean).join(". ");
      if (said) return said;
      break;
    }
    case "invitation.accepted": {
      const joined = members.find((m) => m.id === d.membership_id);
      return `${joined ? joined.name?.trim() || joined.email : "Someone"} accepted an invitation and joined`;
    }
    case "custom_role.archived":
      return str(d.name) ? `Role “${String(d.name)}” retired` : "A role retired";
    case "data_export.requested":
      return "A copy of the organization's data was asked for";
    case "data_export.ready":
      return "The copy of the organization's data is ready to download";
    case "data_export.downloaded":
      return "The copy of the organization's data was downloaded";
    case "org.deletion_cancelled":
      return "The organization will not be deleted";
    case "governance.break_glass":
    case "org.deletion_scheduled":
      if (str(d.reason)) return `Reason: ${String(d.reason)}`;
      break;
  }
  const named = str(d.name) ?? str(d.title);
  if (named) return named;
  return str(d.reason) ? `Reason: ${String(d.reason)}` : "";
}
