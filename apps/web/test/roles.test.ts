import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { can, ROLE_PERMISSIONS } from "@/lib/roles";

describe("role matrix", () => {
  it("names only permissions the API knows", () => {
    // The API's list, read from its source: a renamed permission fails here.
    const source = readFileSync(join(__dirname, "../../api/src/mos/iam/permissions.py"), "utf8");
    const block = source.slice(source.indexOf("PERMISSIONS: Final"), source.indexOf("_READ: Final"));
    const known = new Set([...block.matchAll(/"([a-z_]+\.[a-z_]+)"/g)].map((m) => m[1]));
    expect(ROLE_PERMISSIONS.owner!.size).toBe(known.size);
    for (const perms of Object.values(ROLE_PERMISSIONS)) for (const p of perms) expect(known.has(p)).toBe(true);
  });

  it("matches what each role may do", () => {
    expect(can("viewer", "knowledge.write")).toBe(false);
    expect(can("marketer", "knowledge.write")).toBe(true);
    expect(can("approver", "planning.write")).toBe(false);
    expect(can("admin", "integrations.manage")).toBe(true);
    expect(can("marketer", "integrations.manage")).toBe(false);
    expect(can("admin", "budget.manage")).toBe(false);
    expect(can("custom", "anything.at_all")).toBe(true);
  });
});

describe("money numbers left out of Results", () => {
  it("match the API's list", async () => {
    const { MONEY_PAGE_KPIS } = await import("@/lib/kpi-names");
    const source = readFileSync(join(__dirname, "../../api/src/mos/reports/overview.py"), "utf8");
    const start = source.indexOf("MONEY_KPIS: Final");
    const block = source.slice(start, source.indexOf(")", start));
    const keys = [...block.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect(new Set(keys)).toEqual(new Set(MONEY_PAGE_KPIS));
  });
});
