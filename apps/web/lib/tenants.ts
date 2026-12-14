/**
 * The platform admin area's list of organizations (backlog 1.7.1). The admin API decides
 * who may see it and checks every change again; these helpers only decide what to show.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type Tenant = components["schemas"]["TenantOut"];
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
};
