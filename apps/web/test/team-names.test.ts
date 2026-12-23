import { describe, expect, it } from "vitest";

import { teamFrom, whoElse, writtenBy } from "@/lib/team-names";

const member = (user_id: string, role: string, over: Record<string, unknown> = {}) => ({
  user_id,
  email: `${user_id}@example.test`,
  name: user_id.toUpperCase(),
  role,
  status: "active",
  brand_ids: null,
  ...over,
});

describe("people on a Studio page", () => {
  it("finds the others who can approve in this brand", () => {
    const team = teamFrom(
      [member("me", "owner"), member("ap", "approver"), member("mk", "marketer"), member("gone", "admin", { status: "removed" }), member("other", "approver", { brand_ids: ["b2"] })],
      "me",
      "b1",
    );
    expect(team.otherApprovers).toEqual(["AP"]);
    expect(team.names.mk).toBe("MK");
  });

  it("does not guess when the team cannot be read or a custom role is on it", () => {
    expect(teamFrom(null, "me", "b1")).toEqual({ names: {}, otherApprovers: null });
    expect(teamFrom([member("c", "custom")], "me", "b1").otherApprovers).toBeNull();
    expect(whoElse(null)).toBe("someone else on your team");
    expect(whoElse(["Asha", "Ravi", "Meera"])).toBe("Asha, Ravi or Meera");
  });

  it("names the writer when known", () => {
    expect(writtenBy({ author_type: "user", author_user_id: "u1" }, "the AI writer", { u1: "Asha" })).toBe("Asha");
    expect(writtenBy({ author_type: "user", author_user_id: "u2" }, "the AI writer", {})).toBe("a person");
    expect(writtenBy({ author_type: "agent", author_user_id: null }, "the AI writer", {})).toBe("the AI writer");
  });
});
