import { describe, expect, it } from "vitest";

import { auditActionLabel, auditChange } from "@/lib/audit-log";

const members = [
  { id: "m1", user_id: "u1", name: null, email: "asha@example.test" },
  { id: "m2", user_id: "u2", name: "Ravi", email: "ravi@example.test" },
];
const ev = (action: string, data: Record<string, unknown>, entity_id: string | null = null, entity_type = "x") => ({
  action,
  entity_type,
  entity_id,
  data,
});

describe("activity history in plain words", () => {
  it("names actions as the screens do", () => {
    expect(auditActionLabel("invitation.revoked")).toBe("Invitation withdrawn");
    expect(auditActionLabel("governance.autonomy.set")).toBe("AI autonomy changed");
    expect(auditActionLabel("data_export.requested")).toBe("Data export requested");
  });

  it("says what a settings change changed", () => {
    expect(
      auditChange(
        ev("organization.updated", { before: { default_currency: "INR" }, after: { default_currency: "USD" } }),
        members,
      ),
    ).toBe("Default currency INR → USD");
  });

  it("tells a removal from a role change, and names the member", () => {
    const removed = ev(
      "membership.updated",
      { before: { role: "marketer", status: "active" }, after: { role: "marketer", status: "revoked" } },
      "m1",
    );
    expect(auditChange(removed, members)).toBe("asha@example.test removed from the team");
    const changed = ev(
      "membership.updated",
      { before: { role: "viewer", status: "active", brand_ids: null }, after: { role: "admin", status: "active", brand_ids: null } },
      "m2",
    );
    expect(auditChange(changed, members)).toBe("Ravi: Viewer → Admin");
  });

  it("names a withdrawn invitation from the entry that made it", () => {
    const made = ev("invitation.created", { email: "new@example.test", role: "viewer", brand_ids: null }, "i1");
    const gone = ev("invitation.revoked", {}, "i1");
    expect(auditChange(made, members)).toBe("new@example.test invited as Viewer, all brands");
    expect(auditChange(gone, members, [gone, made])).toBe("Invitation for new@example.test withdrawn");
    expect(auditChange(gone, members)).toBe("An invitation withdrawn");
  });

  it("leaves out billing for pay as you go, and falls back to the kind of thing", () => {
    expect(auditChange(ev("org.plan_requested", { plan: "payg", billing: "monthly" }), members)).toBe("Asked for Pay as you go");
    expect(auditChange(ev("org.plan_set", { plan: "growth_v2", previous: "unlimited", reason: "Asked" }), members)).toBe(
      "Unlimited → Growth: Asked",
    );
    expect(auditChange(ev("thing.done", {}, null, "data_export"), members)).toBe("Data export");
  });
});
