import { describe, expect, it } from "vitest";

import { filterTenants, nextChange, parseFilter, sizeLine, statusCounts, type Tenant } from "@/lib/tenants";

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
