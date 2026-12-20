/**
 * The platform admin area (backlog 1.7.1) and its back office (1.7.3). The admin API decides
 * who may see it and checks every change again; these helpers only decide what to show.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import type { ArtName } from "@/lib/art";
import { formatMinor } from "@/lib/money";

/** The parts of a MetricValue the admin pages show (responses type `period` loosely). */
export type Metric = Pick<Schemas["MetricValue"], "kpi" | "status" | "value" | "unit" | "currency" | "reason" | "rows" | "data_realm">;
export type Tenant = Omit<Schemas["TenantOut"], "ai_cost_month"> & { ai_cost_month?: Metric[] };
export type AuditEvent = Schemas["AdminAuditEventOut"];
export type TenantStatus = Tenant["status"];
export type TenantFilter = "all" | TenantStatus;

export const TENANT_STATUS: Record<TenantStatus, { label: string; tone: Tone }> = {
  active: { label: "Active", tone: "success" },
  suspended: { label: "Suspended", tone: "warning" },
  deleted: { label: "Deleted", tone: "neutral" },
};

/** Which change the operator can make: none once the organization is deleted. */
export function nextChange(status: TenantStatus): "suspend" | "resume" | null {
  if (status === "active") return "suspend";
  if (status === "suspended") return "resume";
  return null;
}

export function parseFilter(value: string | undefined): TenantFilter {
  return value === "active" || value === "suspended" || value === "deleted" ? value : "all";
}

/** Case-insensitive match on the name or the exact id, within the status filter. */
export function filterTenants(tenants: readonly Tenant[], filter: TenantFilter, query: string): Tenant[] {
  const q = query.trim().toLowerCase();
  return tenants.filter(
    (t) =>
      (filter === "all" || t.status === filter) &&
      (q === "" || t.name.toLowerCase().includes(q) || t.id.toLowerCase() === q),
  );
}

/** Counts per status, for the filter's labels. */
export function statusCounts(tenants: readonly Tenant[]): Record<TenantFilter, number> {
  const counts: Record<TenantFilter, number> = { all: tenants.length, active: 0, suspended: 0, deleted: 0 };
  for (const t of tenants) counts[t.status] += 1;
  return counts;
}

/** "1 brand · 3 members". */
export function sizeLine(t: Pick<Tenant, "brands" | "members">): string {
  const plural = (n: number, word: string) => `${n.toLocaleString("en-IN")} ${word}${n === 1 ? "" : "s"}`;
  return `${plural(t.brands, "brand")} · ${plural(t.members, "member")}`;
}

/** Why the admin API refused, in words an operator can act on. */
export const ADMIN_MESSAGES: Record<string, string> = {
  not_platform_admin: "This account is not a platform admin.",
  organization_deleted: "This organization has been deleted and cannot change.",
  already_suspended: "This organization is already suspended. Refresh the page.",
  already_active: "This organization is already active. Refresh the page.",
  not_found: "That organization no longer exists. Refresh the page.",
  validation_failed: "Give a reason of at least 3 characters.",
  month_in_future: "That month has not started yet.",
};

/** The back office's views of one business, in the order of its switcher. */
export const TENANT_VIEWS = [
  { key: "overview", label: "Overview", art: "building" },
  { key: "people", label: "People", art: "users" },
  { key: "usage", label: "Usage and costs", art: "receipt" },
  { key: "audit", label: "Audit trail", art: "history" },
] as const satisfies readonly { key: string; label: string; art: ArtName }[];

/** The icon beside each usage figure. */
export const USAGE_ART: Record<string, ArtName> = {
  "usage.ai_cost": "sparkles",
  "usage.media_cost": "images",
  "usage.posts_published": "megaphone",
  "usage.emails_sent": "mail",
  "usage.whatsapp_messages_sent": "smartphone",
  "usage.observations_synced": "chart-column",
  "usage.active_seats": "users",
  "usage.gateway_decisions": "shield-check",
};

/** The icon beside an audit event, by who did it. */
export function actorArt(actorType: string): ArtName {
  if (actorType === "platform") return "shield-check";
  if (actorType === "agent") return "bot";
  if (actorType === "connector") return "plug";
  if (actorType === "user") return "contact";
  return "settings";
}
export type TenantView = (typeof TENANT_VIEWS)[number]["key"];

export function parseView(value: string | undefined): TenantView {
  return TENANT_VIEWS.some((v) => v.key === value) ? (value as TenantView) : "overview";
}

/**
 * A spend figure in its currency ("US$0.02"), or why it is unavailable. Several currencies
 * are listed side by side, never added up.
 */
export function spendText(figures: readonly Metric[]): string {
  if (figures.length === 0) return "Not known";
  return figures
    .map((f) =>
      f.status === "ok" && f.value !== null && f.currency
        ? formatMinor(Number(f.value), f.currency)
        : `Not known${f.reason ? ` (${f.reason})` : ""}`,
    )
    .join(" + ");
}

/** "3 min ago", "5 h ago", "2 days ago", or the date for older ones. */
export function agoText(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "Never";
  const seconds = Math.max(0, (now.getTime() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "Just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)} h ago`;
  const days = Math.floor(seconds / 86_400);
  if (days < 30) return `${days} ${days === 1 ? "day" : "days"} ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

/** What each usage figure counts, in plain words. */
export const USAGE_LABEL: Record<string, string> = {
  "usage.ai_cost": "AI writing and planning",
  "usage.media_cost": "Pictures and video",
  "usage.posts_published": "Posts published",
  "usage.emails_sent": "Emails sent",
  "usage.whatsapp_messages_sent": "WhatsApp messages sent",
  "usage.observations_synced": "Numbers read from platforms",
  "usage.active_seats": "People active in the month",
  "usage.gateway_decisions": "Actions checked by the rules",
};

/** One usage figure for display: "US$1.20" for money, "1,204" for counts, or why not known. */
export function usageValue(f: Metric): string {
  if (f.status !== "ok" || f.value === null) return `Not known${f.reason ? ` (${f.reason})` : ""}`;
  if (f.unit === "minor" && f.currency) return formatMinor(Number(f.value), f.currency);
  return Number(f.value).toLocaleString("en-IN");
}

/** The usage rows worth showing: money in every currency used, counts for the live realm. */
export function usageRows(figures: readonly Metric[]): Metric[] {
  return figures.filter((f) =>
    f.unit === "minor" ? f.rows > 0 || f.currency === "USD" : f.data_realm == null || f.data_realm === "live",
  );
}

/** The last `count` months as YYYY-MM, newest first (UTC). */
export function recentMonths(now: Date = new Date(), count = 6): string[] {
  const out: string[] = [];
  for (let i = 0; i < count; i += 1) {
    const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - i, 1));
    out.push(`${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`);
  }
  return out;
}

export function monthLabel(month: string): string {
  const [year, m] = month.split("-").map(Number);
  return new Date(Date.UTC(year ?? 2000, (m ?? 1) - 1, 1)).toLocaleDateString("en-IN", {
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** Who did it: the person's email, the platform operator, an AI agent or the system. */
export function actorText(e: Pick<AuditEvent, "actor_type" | "actor_email" | "data">): string {
  if (e.actor_type === "user") return e.actor_email ?? "A person (account removed)";
  if (e.actor_type === "platform") {
    const admin = e.data["admin"];
    return typeof admin === "string" ? `Platform admin (${admin})` : "Platform admin";
  }
  if (e.actor_type === "agent") return "AI team";
  if (e.actor_type === "connector") return "Connected account";
  return "System";
}

/** A short line of the event's details, keys sorted, long values cut. */
export function detailText(data: Record<string, unknown>, max = 140): string {
  const parts = Object.keys(data)
    .sort()
    .filter((k) => k !== "admin")
    .map((k) => {
      const v = data[k];
      const text = typeof v === "string" ? v : JSON.stringify(v);
      return `${k}: ${text}`;
    });
  const line = parts.join(" · ");
  return line.length > max ? `${line.slice(0, max - 1)}…` : line;
}

/** "Owner", "Marketer", or the organization's own role name for a custom role. */
export function roleText(role: string, custom: string | null): string {
  if (role === "custom") return custom ?? "Custom role";
  return role.charAt(0).toUpperCase() + role.slice(1);
}
