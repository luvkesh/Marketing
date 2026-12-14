import { describe, expect, it } from "vitest";

import { brandSummary, grantableRoles, invitationLink, invitationProblem, roleLabel, teamMessage } from "@/lib/team";

describe("team helpers", () => {
  it("lets only owners make owners", () => {
    expect(grantableRoles("owner").map((r) => r.value)).toContain("owner");
    expect(grantableRoles("admin").map((r) => r.value)).toEqual(["admin", "marketer", "approver", "analyst", "viewer"]);
  });

  it("names roles and brands", () => {
    expect(roleLabel("approver")).toBe("Approver");
    expect(roleLabel("custom")).toBe("custom");
    const names = (id: string) => ({ "b-1": "Main" })[id];
    expect(brandSummary(null, names)).toBe("All brands");
    expect(brandSummary(["b-1", "b-9"], names)).toBe("Main, Unknown brand");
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
});
