import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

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
    expect(auditActionLabel("governance.pause.activated")).toBe("Paused");
    expect(auditActionLabel("governance.policy.changed")).toBe("Rules changed");
  });

  it("names loyalty, referral, customer group and booking reminder events", () => {
    expect(auditActionLabel("loyalty.accrued")).toBe("Points earned from orders");
    expect(auditActionLabel("loyalty.adjusted")).toBe("Points changed by hand");
    expect(auditActionLabel("customer_groups.snapshot_made")).toBe("Customer groups worked out");
    expect(auditActionLabel("referral_code.issued")).toBe("Referral code given to a customer");
    expect(auditActionLabel("recovery_rule.active")).toBe("Booking reminders turned on");
    expect(auditActionLabel("recovery_rule.paused_by_sender")).toBe(
      "Booking reminders paused: the person who turned them on can no longer send",
    );
  });

  it("says what a settings change changed", () => {
    expect(
      auditChange(
        ev("organization.updated", { before: { default_currency: "INR" }, after: { default_currency: "USD" } }),
        members,
      ),
    ).toBe("Default currency INR → USD");
  });

  it("says what name a person now goes by", () => {
    expect(auditActionLabel("user.name_changed")).toBe("Name changed");
    expect(auditChange(ev("user.name_changed", { before: { name: null }, after: { name: "Priya" } }), members)).toBe(
      "Now goes by Priya",
    );
    expect(auditChange(ev("user.name_changed", { before: { name: "Priya" }, after: { name: null } }), members)).toBe(
      "Name removed",
    );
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

  it("names the own role and the brands a member got (t3-09, t2-06)", () => {
    const brandName = (id: string) => ({ b1: "Main", b2: "Second" })[id];
    const roleName = (id: string) => ({ r1: "Team helper", r2: "Temp role" })[id];
    const own = ev(
      "membership.updated",
      {
        before: { role: "custom", custom_role_id: "r1", status: "active", brand_ids: ["b1"] },
        after: { role: "custom", custom_role_id: "r2", status: "active", brand_ids: ["b2", "b9"] },
      },
      "m2",
    );
    expect(auditChange(own, members, [], brandName, roleName)).toBe(
      "Ravi: Team helper → Temp role, brands Main → Second and 1 other brand",
    );
    const invited = ev("invitation.created", { email: "new@example.test", role: "marketer", brand_ids: ["b2"] }, "i2");
    expect(auditChange(invited, members, [], brandName)).toBe("new@example.test invited as Marketer, Second");
  });

  it("says the new role of a member restored with another one (v1-N06)", () => {
    const roleName = (id: string) => ({ r2: "Temp role", r3: "Writer" })[id];
    const restored = ev(
      "membership.updated",
      {
        before: { role: "custom", custom_role_id: "r2", status: "revoked", brand_ids: null },
        after: { role: "custom", custom_role_id: "r3", status: "active", brand_ids: null },
      },
      "m2",
    );
    expect(auditChange(restored, members, [], undefined, roleName)).toBe("Ravi restored to the team: Temp role → Writer");
    const plain = ev(
      "membership.updated",
      { before: { role: "viewer", status: "revoked", brand_ids: null }, after: { role: "viewer", status: "active", brand_ids: null } },
      "m2",
    );
    expect(auditChange(plain, members)).toBe("Ravi restored to the team");
  });

  it("names a withdrawn invitation from the entry that made it", () => {
    const made = ev("invitation.created", { email: "new@example.test", role: "viewer", brand_ids: null }, "i1");
    const gone = ev("invitation.revoked", {}, "i1");
    expect(auditChange(made, members)).toBe("new@example.test invited as Viewer, all brands");
    expect(auditChange(gone, members, [gone, made])).toBe("Invitation for new@example.test withdrawn");
    expect(auditChange(gone, members)).toBe("An invitation withdrawn");
  });

  it("names an invitation, brand or business from what the API says the entry is about", () => {
    const about = (e: ReturnType<typeof ev>, a: Record<string, string>) => ({ ...e, about: a });
    const made = about(ev("invitation.created", { role: "viewer", brand_ids: null }, "i3"), { email: "now@example.test" });
    const gone = about(ev("invitation.revoked", {}, "i3"), { email: "now@example.test" });
    expect(auditChange(made, members)).toBe("now@example.test invited as Viewer, all brands");
    expect(auditChange(gone, members)).toBe("Invitation for now@example.test withdrawn");
    expect(auditChange(about(ev("brand.created", {}, "b9", "brand"), { name: "Goa trips" }), members)).toBe("Goa trips");
  });

  it("leaves out billing for pay as you go, and repeats nothing the action already says", () => {
    expect(auditChange(ev("org.plan_requested", { plan: "payg", billing: "monthly" }), members)).toBe("Asked for Pay as you go");
    expect(auditChange(ev("org.plan_set", { plan: "growth_v2", previous: "unlimited", reason: "Asked" }), members)).toBe(
      "Unlimited → Growth: Asked",
    );
    expect(auditChange(ev("thing.done", {}, null, "data_export"), members)).toBe("");
    expect(auditChange(ev("thing.done", { name: "Spring sale" }, null, "campaign"), members)).toBe("Spring sale");
  });

  it("says what was paused, what was retired and who joined", () => {
    const brandName = (id: string) => (id === "b1" ? "Main" : undefined);
    expect(
      auditChange(ev("governance.pause.activated", { scope: "channel", key: "instagram", brand_id: "b1", reason: "Bad post" }), members, [], brandName),
    ).toBe("Instagram channel in Main. Reason: Bad post");
    expect(auditChange(ev("governance.pause.activated", { scope: "org", key: null, brand_id: null }), members)).toBe("Whole organization");
    expect(auditChange(ev("custom_role.archived", { name: "Writer B" }), members)).toBe("Role “Writer B” retired");
    expect(auditChange(ev("invitation.accepted", { membership_id: "m2" }), members)).toBe("Ravi accepted an invitation and joined");
    expect(auditChange(ev("data_export.requested", {}, null, "data_export"), members)).not.toContain("Data export");
    expect(auditChange(ev("org.deletion_cancelled", {}, null, "org_deletion"), members)).toBe("The organization will not be deleted");
  });
});

/**
 * Every action the API writes to the activity history: the action names in its
 * `audit.record(session, ctx, "<action>", …)` calls, and in the constants such calls name.
 */
function auditedActions(): string[] {
  const root = fileURLToPath(new URL("../../api/src/mos", import.meta.url));
  const files: string[] = [];
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (name.endsWith(".py")) files.push(readFileSync(path, "utf8"));
    }
  };
  walk(root);
  const actions = new Set<string>();
  const constants = new Set<string>();
  const passed = new Set<string>();
  const call = /audit\.record\(\s*[\w.]+,\s*[\w.]+,\s*([^,]+?),/g;
  for (const text of files) {
    for (const m of text.matchAll(call)) {
      const arg = (m[1] ?? "").trim();
      for (const lit of arg.matchAll(/"([a-z_]+(?:\.[a-z_]+)+)"/g)) actions.add(lit[1] ?? "");
      if (/^[A-Z_]+$/.test(arg)) constants.add(arg);
      // A helper's parameter ("kind", "event"): the file's own action names, passed in to it.
      if (/^[a-z_]+$/.test(arg)) for (const lit of text.matchAll(/"([a-z_]+(?:\.[a-z_]+)+)"/g)) passed.add(lit[1] ?? "");
    }
  }
  const families = new Set([...actions].map((a) => a.split(".")[0]));
  for (const name of passed) if (families.has(name.split(".")[0])) actions.add(name);
  for (const text of files) {
    for (const m of text.matchAll(/^([A-Z_]+)(?::[^=]+)? = "([a-z_]+(?:\.[a-z_]+)+)"$/gm)) {
      if (constants.has(m[1] ?? "")) actions.add(m[2] ?? "");
    }
  }
  return [...actions].sort();
}

/** Words that belong to the code, not to the people reading the history. */
const CODE_WORDS = /\b(governance|measurement|outbox|vault|driver|execution|ingested|sync run|superseded|versioned|indexnow|voc|seeded|quota|mfa|two step|second step|generation|optimization|planning|notices)\b/i;

describe("every audited action has a plain label", () => {
  const actions = auditedActions();

  it("finds the API's audited actions", () => {
    expect(actions.length).toBeGreaterThan(300);
    expect(actions).toContain("governance.pause.activated");
    expect(actions).toContain("data_export.requested");
  });

  it.each(actions)("%s", (action) => {
    const label = auditActionLabel(action);
    expect(label).not.toMatch(/[._]/);
    expect(label).not.toMatch(CODE_WORDS);
    expect(label.charAt(0)).toBe(label.charAt(0).toUpperCase());
  });
});
