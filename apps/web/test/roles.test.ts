import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { can, rightsIn, ROLE_PERMISSIONS, whoCan } from "@/lib/roles";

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
    const r = (role: string) => ROLE_PERMISSIONS[role]!;
    expect(can(r("viewer"), "knowledge.write")).toBe(false);
    expect(can(r("marketer"), "knowledge.write")).toBe(true);
    expect(can(r("approver"), "planning.write")).toBe(false);
    expect(can(r("admin"), "integrations.manage")).toBe(true);
    expect(can(r("marketer"), "integrations.manage")).toBe(false);
    expect(can(r("admin"), "budget.manage")).toBe(false);
  });
});

describe("a member's rights", () => {
  const me = (role: string, permissions?: string[]) => ({
    memberships: [{ organization_id: "o1", role, ...(permissions ? { permissions } : {}) }],
  });

  it("follow the permissions the API reports, so an own role gets exactly what it was given", () => {
    const rights = rightsIn(me("custom", ["org.read", "governance.manage", "contacts.read"]), "o1");
    expect(can(rights, "governance.manage")).toBe(true);
    expect(can(rights, "contacts.read")).toBe(true);
    // Never every control: what the role lacks stays hidden.
    expect(can(rights, "integrations.manage")).toBe(false);
    expect(can(rights, "org.update")).toBe(false);
  });

  it("fall back to the built-in matrix, and give an undescribed own role nothing", () => {
    expect(can(rightsIn(me("admin"), "o1"), "org.update")).toBe(true);
    expect(can(rightsIn(me("custom"), "o1"), "brand.read")).toBe(false);
    expect(rightsIn(me("owner"), "elsewhere").size).toBe(0);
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

describe("who-can sentences to a reader who holds the right (v1-N07)", () => {
  it("names the reader first and the rest of their role as others", () => {
    expect(whoCan("governance.manage", { reader: "admin" })).toBe("You, your Super Admin and other admins");
    expect(whoCan("governance.manage", { reader: "owner" })).toBe("You and admins");
    expect(whoCan("governance.manage", { reader: "viewer" })).toBe("Your Super Admin and admins");
    expect(
      whoCan("integrations.manage", { reader: "marketer", roles: [{ name: "Everything allowed", permissions: ["integrations.manage"] }] }),
    ).toBe("Your Super Admin, admins and people with the “Everything allowed” role");
  });
});
