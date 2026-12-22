import { roleLabel } from "@/lib/team";

/**
 * Activity history in plain words: an audit event's action code ("data_export.requested")
 * as a person reads it ("Data export requested"). The code stays on the row as its title.
 */
const WORDS: Record<string, string> = {
  org: "organization",
  kpi: "KPI",
  mfa: "second factor",
  ai: "AI",
  qa: "quality check",
  seo: "search",
  url: "link",
  id: "",
};

/** Actions named the way the app's screens name them ("Withdraw", not "revoke"). */
const ACTION_LABELS: Record<string, string> = {
  "organization.created": "Business created",
  "organization.updated": "Business settings changed",
  "brand.created": "Brand added",
  "membership.created": "Joined the team",
  "membership.updated": "Team member changed",
  "invitation.created": "Invitation made",
  "invitation.revoked": "Invitation withdrawn",
  "invitation.accepted": "Invitation accepted",
  "custom_role.created": "Role made",
  "custom_role.updated": "Role changed",
  "custom_role.archived": "Role retired",
  "governance.autonomy.set": "AI autonomy changed",
  "governance.pause.released": "Pause released",
  "governance.break_glass": "Emergency stop",
  "org.plan_requested": "Plan asked for",
  "org.plan_request_withdrawn": "Plan request taken back",
  "org.plan_request_declined": "Plan request declined",
  "org.plan_set": "Plan changed",
  "org.deletion_scheduled": "Account deletion scheduled",
  "org.deletion_cancelled": "Account deletion cancelled",
};

export function auditActionLabel(action: string): string {
  const named = ACTION_LABELS[action];
  if (named) return named;
  const words = action
    .split(/[._]/)
    .map((w) => WORDS[w] ?? w)
    .filter(Boolean)
    .join(" ");
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : action;
}

/** Who did it, for a person's entry: their name, else their email, else "A former member". */
export function auditPerson(
  actorId: string | null | undefined,
  members: readonly { user_id: string; name: string | null; email: string }[],
): string {
  const m = actorId ? members.find((x) => x.user_id === actorId) : undefined;
  return m ? m.name?.trim() || m.email : "A former member";
}

type Member = { id: string; user_id: string; name: string | null; email: string };
type Event = { action: string; entity_type: string; entity_id: string | null; data: Record<string, unknown> };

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
const role = (v: unknown): string => (str(v) ? roleLabel(String(v), "one of your own roles") : "no role");
const planName = (key: unknown): string => {
  const k = str(key) ?? "a plan";
  if (k.startsWith("payg")) return "Pay as you go";
  const bare = k.replace(/_v\d+$/, "");
  return bare.charAt(0).toUpperCase() + bare.slice(1);
};
const brands = (ids: unknown): string =>
  ids === null ? "all brands" : Array.isArray(ids) ? `${ids.length} ${ids.length === 1 ? "brand" : "brands"}` : "";

/**
 * What an entry changed, in one plain sentence from its data ("Default currency INR → USD",
 * "asha@example.com removed from the team"); for an action with no sentence here, the kind
 * of thing it changed. `page` is the rest of the page shown, to name a withdrawn invitation
 * from the entry that made it.
 */
export function auditChange(e: Event, members: readonly Member[], page: readonly Event[] = []): string {
  const d = e.data;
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
      if (before.status !== after.status && after.status === "active") return `${who} restored to the team`;
      const parts: string[] = [];
      if (before.role !== after.role || before.custom_role_id !== after.custom_role_id) {
        parts.push(`${role(before.role)} → ${role(after.role)}`);
      }
      if (JSON.stringify(before.brand_ids ?? null) !== JSON.stringify(after.brand_ids ?? null)) {
        parts.push(`brands ${brands(before.brand_ids ?? null)} → ${brands(after.brand_ids ?? null)}`);
      }
      return parts.length > 0 ? `${who}: ${parts.join(", ")}` : `${who}: rights saved, nothing changed`;
    }
    case "invitation.created":
      return `${str(d.email) ?? "Someone"} invited as ${role(d.role)}, ${brands(d.brand_ids ?? null)}`;
    case "invitation.revoked": {
      const made = page.find((x) => x.action === "invitation.created" && x.entity_id === e.entity_id);
      const email = made ? str(made.data.email) : null;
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
    case "data_export.failed":
      return str(d.error) ?? "The export could not be made";
    case "brand.created":
    case "organization.created":
      if (str(d.name)) return String(d.name);
      break;
    case "governance.pause.released":
    case "governance.break_glass":
    case "org.deletion_scheduled":
      if (str(d.reason)) return `Reason: ${String(d.reason)}`;
      break;
  }
  return auditActionLabel(e.entity_type);
}
