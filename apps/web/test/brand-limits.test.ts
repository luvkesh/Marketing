import { describe, expect, it } from "vitest";

import { forbiddenDigest, forbiddenRight } from "@/lib/forbidden";
import { problemState } from "@/lib/form";
import { mayLift } from "@/lib/pauses";
import { canOrgWide, myBrands } from "@/lib/roles";
import { invitationProblem } from "@/lib/team";

const me = (brand_ids: string[] | null, permissions = ["org.read", "org.update", "brand.manage", "governance.manage"]) => ({
  memberships: [{ organization_id: "o1", role: "custom", permissions, brand_ids }],
});

describe("whole-business controls (t2-09, t2-10, t5-05, t5-06)", () => {
  it("are offered only with the right and every brand", () => {
    expect(canOrgWide(me(null), "o1", "brand.manage")).toBe(true);
    expect(canOrgWide(me(["b1"]), "o1", "brand.manage")).toBe(false);
    expect(canOrgWide(me(null, ["org.read"]), "o1", "org.update")).toBe(false);
    expect(canOrgWide(me(null), "elsewhere", "org.update")).toBe(false);
  });

  it("read the brands from /me, every brand when not given", () => {
    expect(myBrands(me(["b1", "b2"]), "o1")).toEqual(["b1", "b2"]);
    expect(myBrands(me(null), "o1")).toBeNull();
    expect(myBrands({ memberships: [{ organization_id: "o1" }] }, "o1")).toBeNull();
  });

  it("let a brand-limited person lift only their brands' own pauses", () => {
    expect(mayLift({ brand_id: null }, null)).toBe(true);
    expect(mayLift({ brand_id: "b2" }, null)).toBe(true);
    expect(mayLift({ brand_id: null }, ["b1"])).toBe(false);
    expect(mayLift({ brand_id: "b2" }, ["b1"])).toBe(false);
    expect(mayLift({ brand_id: "b1" }, ["b1"])).toBe(true);
  });

  it("explain a refusal by brands, not by the role", () => {
    const brands = problemState({ type: "about:blank", status: 403, code: "exceeds_own_brands", title: "x" }).error;
    expect(brands).toMatch(/brands you work on/);
    expect(brands).not.toMatch(/role/i);
    const whole = problemState({ type: "about:blank", status: 403, code: "all_brands_required", title: "x" }).error;
    expect(whole).toMatch(/every brand/);
    const retired = problemState({ type: "about:blank", status: 409, code: "role_archived", title: "x" }).error;
    expect(retired).toMatch(/Choose another role/);
  });
});

describe("a page the role does not open (t2-01, t2-08)", () => {
  it("names the right the API asked for", () => {
    const digest = forbiddenDigest("requires 'members.read'");
    expect(forbiddenRight(digest)).toBe("members.read");
    expect(forbiddenDigest("requires 'members.read'")).not.toBe(digest);
    expect(forbiddenRight(forbiddenDigest(undefined))).toBe("");
  });

  it("leaves other errors alone", () => {
    expect(forbiddenRight(undefined)).toBeNull();
    expect(forbiddenRight("123456")).toBeNull();
  });
});

describe("an invitation to a suspended business (t5-10)", () => {
  it("says nobody can join it yet", () => {
    expect(invitationProblem("organization_suspended")).toMatch(/suspended/);
  });
});
