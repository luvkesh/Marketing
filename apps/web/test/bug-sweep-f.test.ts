import { describe, expect, it } from "vitest";

import { auditActionLabel, auditPerson } from "@/lib/audit-log";
import { ADMIN_MESSAGES, NOT_ADMIN_TEXT, auditPrefix, isTenantId, monthOf, recentMonths, regionName, tenantName } from "@/lib/tenants";

describe("activity history says who did it", () => {
  const members = [
    { user_id: "u1", name: "Asha Rao", email: "asha@example.test" },
    { user_id: "u2", name: null, email: "dev@example.test" },
    { user_id: "u3", name: "  ", email: "blank@example.test" },
  ];
  it("names the member, else their email, else a former member", () => {
    expect(auditPerson("u1", members)).toBe("Asha Rao");
    expect(auditPerson("u2", members)).toBe("dev@example.test");
    expect(auditPerson("u3", members)).toBe("blank@example.test");
    expect(auditPerson("gone", members)).toBe("A former member");
    expect(auditPerson(null, members)).toBe("A former member");
  });
  it("names what changed in words", () => {
    expect(auditActionLabel("org_deletion")).toBe("Organization deletion");
  });
});

describe("back office", () => {
  it("shows a stand-in for a business saved with a blank name", () => {
    expect(tenantName("   ")).toBe("(no name)");
    expect(tenantName(" Acme ")).toBe("Acme");
  });
  it("names data regions as places", () => {
    expect(regionName("ap-south-1")).toBe("Mumbai (India)");
    expect(regionName("xx-new-9")).toBe("xx-new-9");
  });
  it("knows a business ID from anything else in the link", () => {
    expect(isTenantId("01a29320-1fa4-7abc-8def-0123456789ab")).toBe(true);
    expect(isTenantId("not-a-uuid")).toBe(false);
  });
  it("lower-cases an audit filter and flags one it cannot use", () => {
    expect(auditPrefix("ORG.")).toEqual({ prefix: "org.", invalid: false });
    expect(auditPrefix("org;drop")).toEqual({ prefix: undefined, invalid: true });
    expect(auditPrefix(undefined)).toEqual({ prefix: undefined, invalid: false });
  });
  it("offers no months before the business joined", () => {
    const now = new Date("2026-12-20T00:00:00Z");
    expect(recentMonths(now, 6, "2026-11-03T10:00:00Z")).toEqual(["2026-12", "2026-11"]);
    expect(recentMonths(now, 3, "2020-01-01T00:00:00Z")).toEqual(["2026-12", "2026-11", "2026-10"]);
    // A business that joined this month still has this month.
    expect(recentMonths(now, 6, "2026-12-20T00:00:00Z")).toEqual(["2026-12"]);
    expect(monthOf("2026-07-31T23:59:59Z")).toBe("2026-07");
  });
  it("says so when a business is already on the chosen plan", () => {
    expect(ADMIN_MESSAGES.already_on_plan).toMatch(/already on that plan/);
  });
  it("tells a customer who reached the back office plainly, with no server settings named", () => {
    const text = `${ADMIN_MESSAGES.not_platform_admin ?? ""} ${NOT_ADMIN_TEXT}`;
    expect(text).toMatch(/AutoGrow X team only/);
    expect(text).not.toMatch(/PLATFORM_ADMIN|SUBJECTS|platform admin/);
  });
});
