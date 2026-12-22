import { describe, expect, it } from "vitest";

import {
  actorText,
  agoText,
  detailText,
  filterTenants,
  nextChange,
  parseFilter,
  parseView,
  recentMonths,
  roleText,
  sizeLine,
  spendText,
  statusCounts,
  type Tenant,
  usageRows,
  usageValue,
} from "@/lib/tenants";

const tenant = (name: string, status: Tenant["status"], id = `${name}-id`): Tenant => ({
  id,
  name,
  status,
  data_realm: "live",
  created_at: "2026-12-13T10:00:00Z",
  brands: 1,
  members: 2,
  purge_after: null,
});

const tenants = [tenant("Aertrip", "active"), tenant("Acme Travel", "suspended"), tenant("Deleted organization", "deleted")];

describe("platform admin tenants", () => {
  it("offers suspend or resume, and nothing for a deleted organization", () => {
    expect(nextChange("active")).toBe("suspend");
    expect(nextChange("suspended")).toBe("resume");
    expect(nextChange("deleted")).toBeNull();
  });

  it("filters by status and by name or exact id", () => {
    expect(filterTenants(tenants, "all", "").map((t) => t.name)).toHaveLength(3);
    expect(filterTenants(tenants, "suspended", "").map((t) => t.name)).toEqual(["Acme Travel"]);
    expect(filterTenants(tenants, "all", "  aer ").map((t) => t.name)).toEqual(["Aertrip"]);
    expect(filterTenants(tenants, "all", "acme travel-id").map((t) => t.name)).toEqual(["Acme Travel"]);
    expect(filterTenants(tenants, "active", "acme")).toEqual([]);
  });

  it("reads only known filters", () => {
    expect(parseFilter("suspended")).toBe("suspended");
    expect(parseFilter("everything")).toBe("all");
    expect(parseFilter(undefined)).toBe("all");
  });

  it("counts per status and words sizes", () => {
    expect(statusCounts(tenants)).toEqual({ all: 3, active: 1, suspended: 1, deleted: 1 });
    expect(sizeLine({ brands: 1, members: 1 })).toBe("1 brand · 1 member");
    expect(sizeLine({ brands: 0, members: 12 })).toBe("0 brands · 12 members");
  });
});

describe("platform back office", () => {
  const cost = (value: string | null, currency = "USD", status: "ok" | "unavailable" = "ok") => ({
    kpi: "usage.ai_and_media_cost",
    status,
    value,
    unit: "minor",
    currency,
    reason: status === "ok" ? null : "no minor unit size is known",
    rows: 1,
    data_realm: null,
  });

  it("shows spend in each currency, and says when it is not known", () => {
    expect(spendText([cost("250")])).toMatch(/2\.50/);
    expect(spendText([cost("250"), cost("100", "INR")])).toMatch(/2\.50.*\+.*1\.00/);
    expect(spendText([cost(null, "XYZ", "unavailable")])).toBe("Not known (no minor unit size is known)");
    expect(spendText([])).toBe("Not known");
  });

  it("says how long ago, and Never for nothing", () => {
    const now = new Date("2026-12-20T12:00:00Z");
    expect(agoText(null, now)).toBe("Never");
    expect(agoText("2026-12-20T11:59:30Z", now)).toBe("Just now");
    expect(agoText("2026-12-20T11:30:00Z", now)).toBe("30 min ago");
    expect(agoText("2026-12-20T07:00:00Z", now)).toBe("5 h ago");
    expect(agoText("2026-12-19T12:00:00Z", now)).toBe("1 day ago");
    expect(agoText("2026-10-01T12:00:00Z", now)).toBe("1 Oct 2026");
  });

  it("lists recent months and parses the view", () => {
    expect(recentMonths(new Date("2026-02-10T00:00:00Z"), 3)).toEqual(["2026-02", "2026-01", "2025-12"]);
    expect(parseView("audit")).toBe("audit");
    expect(parseView("anything")).toBe("overview");
  });

  it("keeps money rows used or in USD, and live counts only", () => {
    const rows = usageRows([
      { ...cost("0"), kpi: "usage.ai_cost", rows: 0 },
      { ...cost("0", "INR"), kpi: "usage.ai_cost", rows: 0 },
      { ...cost("5", "INR"), kpi: "usage.media_cost", rows: 2 },
      { ...cost("3"), unit: "count", currency: null, kpi: "usage.posts_published", data_realm: "live" },
      { ...cost("9"), unit: "count", currency: null, kpi: "usage.posts_published", data_realm: "demo" },
    ]);
    expect(rows.map((r) => `${r.kpi}:${r.currency ?? r.data_realm}`)).toEqual([
      "usage.ai_cost:USD",
      "usage.media_cost:INR",
      "usage.posts_published:live",
    ]);
    expect(usageValue({ ...cost("1204"), unit: "count", currency: null })).toBe("1,204");
  });

  it("names who did it and shortens the details", () => {
    expect(actorText({ actor_type: "user", actor_email: "a@b.test", data: {} })).toBe("a@b.test");
    expect(actorText({ actor_type: "platform", actor_email: null, data: { admin: "op@x.test" } })).toBe(
      "Platform admin (op@x.test)",
    );
    expect(actorText({ actor_type: "agent", actor_email: null, data: {} })).toBe("AI team");
    expect(detailText({ reason: "Unpaid", admin: "op@x.test", n: 2 })).toBe("n: 2 · reason: Unpaid");
    expect(detailText({ text: "x".repeat(300) }, 20)).toHaveLength(20);
    expect(roleText("custom", "Agency")).toBe("Agency");
    expect(roleText("marketer", null)).toBe("Marketer");
    // The product's name for the role, never the raw key (t5-11).
    expect(roleText("owner", null)).toBe("Super Admin");
    expect(roleText("custom", null)).toBe("Own role");
  });
});
