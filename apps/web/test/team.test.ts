import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import {
  brandSummary,
  canGive,
  grantableRoles,
  invitationLink,
  invitationProblem,
  myRights,
  parseRoleChoice,
  RIGHT_GROUPS,
  rightLabel,
  rightsInOrder,
  roleChoice,
  memberRoleLabel,
  roleLabel,
  roleRetired,
  rolesHolding,
  type RolesOut,
  teamMessage,
} from "@/lib/team";

describe("team helpers", () => {
  it("lets only owners make owners", () => {
    expect(grantableRoles("owner").map((r) => r.value)).toContain("owner");
    expect(grantableRoles("admin").map((r) => r.value)).toEqual(["admin", "marketer", "approver", "analyst", "viewer"]);
  });

  it("names roles and brands", () => {
    expect(roleLabel("approver")).toBe("Approver");
    expect(roleLabel("owner")).toBe("Super Admin");
    expect(roleLabel("custom", "Content writer")).toBe("Content writer");
    expect(roleLabel("custom")).toBe("A retired role");
    const names = (id: string) => ({ "b-1": "Main" })[id];
    expect(brandSummary(null, names)).toBe("All brands");
    // Brands this person cannot see are counted, never called unknown (t3-11, t2-15).
    expect(brandSummary(["b-1", "b-9"], names)).toBe("Main and 1 other brand");
    expect(brandSummary(["b-8", "b-9"], names)).toBe("2 brands");
    expect(brandSummary(["b-1", "b-7", "b-9"], names)).toBe("Main and 2 other brands");
    expect(brandSummary(["b-1"], names)).toBe("Main");
  });

  it("builds the link the invited person opens, with its secret in the query", () => {
    const link = invitationLink("https://app.example.com", "org-1", "inv-1", "s3cr/et+");
    expect(link).toBe("https://app.example.com/invitations/org-1/inv-1?token=s3cr%2Fet%2B");
    expect(new URL(link).searchParams.get("token")).toBe("s3cr/et+");
  });

  it("explains why a link cannot be used", () => {
    expect(invitationProblem("invitation_expired")).toMatch(/expired/);
    expect(invitationProblem("invitation_revoked")).toMatch(/withdrawn/);
    expect(invitationProblem("invitation_accepted")).toMatch(/already been used/);
    expect(invitationProblem(undefined)).toMatch(/not valid/);
    expect(teamMessage(["removed"])).toMatch(/removed/);
    expect(teamMessage("other")).toBeNull();
  });

  it("names every right the API has, once", () => {
    const source = readFileSync(join(__dirname, "../../api/src/mos/iam/permissions.py"), "utf8");
    const block = source.slice(source.indexOf("PERMISSIONS: Final"), source.indexOf("_READ: Final"));
    const api = [...block.matchAll(/"([a-z_]+\.[a-z_]+)"/g)].map((m) => m[1]).sort();
    const named = RIGHT_GROUPS.flatMap((g) => g.rights.map((r) => r.key));
    expect(api.length).toBeGreaterThan(30);
    expect([...named].sort()).toEqual(api);
    expect(new Set(named).size).toBe(named.length);
    expect(rightLabel("members.manage")).toBe("Invite people and change their rights");
    expect(rightLabel("new.thing")).toBe("new.thing");
  });

  it("lists a role's rights in the Roles page's order, unknown ones last", () => {
    expect(rightsInOrder(["new.thing", "members.read", "audit.read", "org.read"])).toEqual([
      "org.read",
      "audit.read",
      "members.read",
      "new.thing",
    ]);
  });

  it("works out a person's rights from their role, built-in or the business's own", () => {
    const roles = {
      built_in: [{ name: "viewer", permissions: ["org.read"], privileged: false }],
      custom: [
        { id: "r-1", name: "Writer", permissions: ["creative.write"], status: "active" },
        { id: "r-2", name: "Old", permissions: ["ads.manage"], status: "archived" },
      ],
      grantable_permissions: [],
    } as unknown as RolesOut;
    expect([...myRights(roles, { role: "viewer", custom_role_id: null })]).toEqual(["org.read"]);
    expect([...myRights(roles, { role: "custom", custom_role_id: "r-1" })]).toEqual(["creative.write"]);
    expect(myRights(roles, { role: "custom", custom_role_id: "r-2" }).size).toBe(0);
    expect(myRights(roles, undefined).size).toBe(0);
    expect(canGive(["org.read"], new Set(["org.read", "brand.read"]))).toBe(true);
    expect(canGive(["ads.manage"], new Set(["org.read"]))).toBe(false);
  });

  it("reads a role picked in a form", () => {
    const id = "0b0e7c1e-4f7a-4a43-9a0e-0f6c2d9e1a11";
    expect(roleChoice({ role: "custom", custom_role_id: id })).toBe(`custom:${id}`);
    expect(roleChoice({ role: "admin", custom_role_id: null })).toBe("admin");
    expect(parseRoleChoice(`custom:${id}`)).toEqual({ custom_role_id: id });
    expect(parseRoleChoice("marketer")).toEqual({ role: "marketer" });
    expect(parseRoleChoice("custom:nope")).toBeNull();
    expect(parseRoleChoice("custom")).toBeNull();
  });
});

describe("team wording from the roles list", () => {
  const custom = (id: string, name: string, permissions: string[], status: "active" | "archived" = "active") => ({
    id,
    name,
    editable: true,
    version: 1,
    permissions,
    status,
    privileged: false,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
  });
  const roles: RolesOut = {
    built_in: [
      { name: "owner", permissions: ["members.manage", "org.read"], privileged: true },
      { name: "admin", permissions: ["members.manage", "org.read"], privileged: true },
      { name: "viewer", permissions: ["org.read"], privileged: false },
    ],
    custom: [
      custom("r1", "Team helper", ["org.read", "members.manage"]),
      custom("r2", "Old helper", ["members.manage"], "archived"),
      custom("r3", "Writer", ["org.read"]),
    ],
    grantable_permissions: [],
  };

  it("names every role that may invite people, own roles too (t3-10, t2-12)", () => {
    expect(rolesHolding(roles, "members.manage")).toBe("Super Admin, Admin and Team helper");
    expect(rolesHolding(roles, "nothing.at_all")).toBe("");
  });

  it("marks a retired own role (t2-04)", () => {
    const retired = { role: "custom" as const, custom_role_id: "r2", custom_role_name: "Old helper" };
    expect(memberRoleLabel(retired, roles)).toBe("Old helper (retired)");
    expect(roleRetired(retired, roles)).toBe(true);
    const live = { role: "custom" as const, custom_role_id: "r1", custom_role_name: "Team helper" };
    expect(memberRoleLabel(live, roles)).toBe("Team helper");
    expect(roleRetired(live, roles)).toBe(false);
    expect(roleRetired({ role: "admin" as const, custom_role_id: null }, roles)).toBe(false);
  });
});
