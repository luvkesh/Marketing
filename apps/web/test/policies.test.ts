import { describe, expect, it } from "vitest";

import {
  changeNote,
  channelChoices,
  compareWithCurrent,
  conditionLabel,
  daysLabel,
  edited,
  parseRule,
  readDraft,
  restoreSummary,
  type Rule,
  ruleId,
  ruleValues,
  scopeLabel,
  splitList,
} from "@/lib/policies";

const names = (id: string) => ({ "b-1": "Main" })[id];
const EVERYWHERE = { action_types: [], departments: [], channels: [], brand_ids: [] };

function rule(id: string, when: Rule["when"], extra: Partial<Rule> = {}): Rule {
  return { id, description: `Rule ${id}`, scope: EVERYWHERE, when, effect: "deny", mode: "enforce", ...extra };
}

const TERMS: Rule["when"] = { kind: "contains_terms", terms: ["guaranteed", "risk-free"] };

describe("policy rules", () => {
  it("says what a rule checks and where", () => {
    expect(conditionLabel(TERMS)).toBe("Content mentions “guaranteed”, “risk-free”");
    expect(conditionLabel({ kind: "cost_above", amount_minor: 500000, currency: "INR" })).toBe(
      "Estimated cost is above ₹5,000.00 (an unknown cost counts as above)",
    );
    expect(
      conditionLabel({ kind: "outside_hours", timezone: "Asia/Kolkata", start: "09:00:00", end: "18:30:00", days: [1, 2, 3, 4, 5] }),
    ).toBe("Requested outside 09:00–18:30, Mon–Fri, Asia/Kolkata time");
    expect(conditionLabel({ kind: "number_above", path: "budget.change_percent", value: "20" })).toBe(
      "budget.change_percent in the action is above 20 (a missing number counts as above)",
    );
    expect(scopeLabel(EVERYWHERE, names)).toBe("every action · every department · every channel · every brand");
    expect(
      scopeLabel(
        { action_types: ["content.publish"], departments: ["organic_social"], channels: ["instagram"], brand_ids: ["b-1", "b-9"] },
        names,
      ),
    ).toBe("Publish content · Social posts · Instagram · Main, another brand");
    expect(daysLabel([7, 1, 2, 3, 4, 5, 6])).toBe("every day");
    expect(daysLabel([1, 3, 6])).toBe("Mon, Wed, Sat");
    expect(daysLabel([6, 7])).toBe("Sat, Sun");
  });

  it("names new rules after their description, uniquely", () => {
    expect(ruleId("Never promise guaranteed returns!", [])).toBe("never-promise-guaranteed-returns");
    expect(ruleId("Never promise guaranteed returns", ["never-promise-guaranteed-returns"])).toBe(
      "never-promise-guaranteed-returns-2",
    );
    expect(ruleId("¡¡¡", [])).toBe("rule");
    expect(ruleId("Spend above five thousand rupees on any single post needs a person", [])).toBe(
      "spend-above-five-thousand-rupees-on",
    );
    expect(splitList("guaranteed, risk-free\n\nguaranteed\n  100% safe ")).toEqual(["guaranteed", "risk-free", "100% safe"]);
  });

  it("reads a rule from the form, with messages a person can act on", () => {
    const form = {
      kind: "cost_above",
      description: "Big spends need a person",
      effect: "require_approval",
      mode: "dry_run",
      amount: "5,000.50",
      currency: "inr",
      action_types: ["content.publish", "content.publish"],
      departments: "organic_social",
      channels: "Instagram, facebook",
      brands: ["b-1"],
    };
    expect(readDraft(form, { taken: [] })).toEqual({
      rule: {
        id: "big-spends-need-a-person",
        description: "Big spends need a person",
        scope: {
          action_types: ["content.publish"],
          departments: ["organic_social"],
          channels: ["instagram", "facebook"],
          brand_ids: ["b-1"],
        },
        when: { kind: "cost_above", amount_minor: 500050, currency: "INR" },
        effect: "require_approval",
        mode: "dry_run",
      },
    });
    const problem = (search: Record<string, string | string[]>) => {
      const found = readDraft({ ...form, ...search }, { taken: [] });
      return "problem" in found ? found.problem : null;
    };
    // Channels come from the list, so a typo ("fb") can't make a rule that never matches.
    expect(problem({ channels: ["instagram", "fb"] })).toBe("Choose channels from the list.");
    expect(problem({ channels: ["instagram", "facebook"] })).toBeNull();
    expect(channelChoices(["crm"]).map((c) => c.label)).toContain("Instagram");
    expect(channelChoices(["crm"]).at(-1)?.value).toBe("crm");
    expect(problem({ kind: "guess" })).toBe("Choose what the rule checks.");
    expect(problem({ description: "no" })).toMatch(/^Describe the rule/);
    expect(problem({ effect: "" })).toBe("Choose what happens when the rule matches.");
    expect(problem({ amount: "5.001" })).toMatch(/^Enter the amount/);
    expect(problem({ amount: "-1" })).toMatch(/^Enter the amount/);
    expect(problem({ kind: "contains_terms", terms: " , " })).toBe("Enter at least one word or phrase.");
    expect(problem({ kind: "contains_terms", terms: "x".repeat(101) })).toMatch(/longer than 100 characters/);
    const hours = { kind: "outside_hours", timezone: "Asia/Kolkata", start: "18:00", end: "09:00", days: ["1"] };
    expect(problem(hours)).toBe("The window must start before it ends, on the same day.");
    expect(problem({ ...hours, start: "08:00", days: [] })).toBe("Pick at least one working day.");
    expect(problem({ ...hours, start: "8am" })).toMatch(/^Enter the window as times/);
    // A made-up currency or time zone is caught at review, not by the API after saving.
    expect(problem({ currency: "zzz" })).toBe("ZZZ is not a currency. Use a code such as INR, USD or EUR.");
    expect(problem({ ...hours, start: "08:00", timezone: "Not/AZone" })).toMatch(/^Not\/AZone is not a time zone we know/);
    expect(problem({ ...hours, start: "08:00", timezone: "Europe/London" })).toBeNull();
    expect(problem({ kind: "number_above", path: "budget..x", value: "2" })).toMatch(/^Enter the number's name/);
    expect(problem({ kind: "number_above", path: "budget.change_percent", value: "2e3" })).toMatch(/^Enter the limit/);
  });

  it("keeps a changed rule's id and starts the form from what it says now", () => {
    const hours = rule(
      "quiet-hours",
      { kind: "outside_hours", timezone: "Asia/Kolkata", start: "09:00:00", end: "18:00:00", days: [1, 2, 3, 4, 5] },
      { effect: "require_approval", scope: { ...EVERYWHERE, channels: ["instagram", "x"] } },
    );
    const values = ruleValues(hours);
    expect(values).toMatchObject({ start: "09:00", end: "18:00", days: ["1", "2", "3", "4", "5"], channels: ["instagram", "x"] });
    const draft = readDraft({ ...values, description: "Office hours only" }, { taken: ["quiet-hours"], editing: hours });
    expect(draft).toEqual({
      rule: { ...hours, description: "Office hours only", when: { ...hours.when, start: "09:00", end: "18:00" } },
    });
    const cost = rule("cost", { kind: "cost_above", amount_minor: 129950, currency: "INR" });
    expect(ruleValues(cost)).toMatchObject({ amount: "1299.50", currency: "INR" });
    expect(readDraft(ruleValues(cost), { taken: [], editing: cost })).toEqual({ rule: cost });
    const terms = rule("terms", TERMS, { mode: "dry_run" });
    expect(readDraft(ruleValues(terms), { taken: [], editing: terms })).toEqual({ rule: terms });
  });

  it("edits the whole set one change at a time", () => {
    const [a, b] = [rule("a", TERMS), rule("b", TERMS, { mode: "dry_run" })];
    const c = rule("c", TERMS);
    expect(edited([a], { add: b })).toEqual([a, b]);
    expect(edited([a, b], { replace: "a", rule: c })).toEqual([c, b]);
    expect(edited([a, b], { remove: "a" })).toEqual([b]);
    expect(edited([a, b], { id: "b", mode: "enforce" })).toEqual([a, { ...b, mode: "enforce" }]);
    // Someone removed it meanwhile: nothing to change.
    expect(edited([a], { remove: "b" })).toBeNull();
    expect(edited([a], { replace: "b", rule: c })).toBeNull();
    expect(changeNote("added", a)).toBe("Added “Rule a”");
    expect(changeNote("dry_run", a)).toBe("Put “Rule a” on trial run");
    expect(changeNote("enforce", a)).toBe("Enforced “Rule a”");
    expect(changeNote("removed", { description: "x".repeat(600) })).toHaveLength(500);
    expect(parseRule(JSON.stringify(a))).toEqual(a);
    expect(parseRule("[1]")).toBeNull();
    expect(parseRule("{")).toBeNull();
  });

  it("compares an earlier version with the current rules", () => {
    const a = rule("a", TERMS);
    const b = rule("b", { kind: "cost_above", amount_minor: 100, currency: "INR" });
    const c = rule("c", TERMS, { mode: "dry_run" });
    // Key order does not matter, only content.
    const sameA: Rule = {
      mode: "enforce",
      effect: "deny",
      when: { terms: ["guaranteed", "risk-free"], kind: "contains_terms" },
      scope: EVERYWHERE,
      description: "Rule a",
      id: "a",
    };
    const changedB = { ...b, effect: "require_approval" as const };
    const d = rule("d", TERMS);
    const comparison = compareWithCurrent([a, b, c], [sameA, changedB, d]);
    expect(comparison.rules.map((r) => [r.rule.id, r.change])).toEqual([
      ["a", "same"],
      ["b", "changed"],
      ["c", "gone"],
    ]);
    expect(comparison.added.map((r) => r.id)).toEqual(["d"]);
    expect(restoreSummary(comparison)).toBe(
      "Restoring it would bring back 1 rule, put 1 rule back as it was and remove 1 rule added since.",
    );
    expect(restoreSummary(compareWithCurrent([a, c], [a]))).toBe("Restoring it would bring back 1 rule.");
    expect(restoreSummary(compareWithCurrent([], [a, b]))).toBe("Restoring it would remove 2 rules added since.");
    expect(restoreSummary(compareWithCurrent([a], [sameA]))).toBe("These are the same rules as the current version.");
  });
});
