import { describe, expect, it } from "vitest";

import { guidedSetup, nextThings, setupSummary, waitingCounts } from "@/lib/home";
import { type Progress, progressOf, STEPS, stepsLeft } from "@/lib/onboarding";

const none: Progress = { start: false, business: false, website: false, goals: false, competitors: false, ads: false, accounts: false };

const things = (over: Partial<Parameters<typeof nextThings>[0]> = {}) =>
  nextThings({
    profile: null,
    guidelines: { confirmed: [], missing_sections: [1, 2], pending_proposals: [] },
    objectives: [],
    weights: { version: null },
    readyDocuments: 0,
    confirmedFacts: 0,
    ...over,
  });

describe("Home", () => {
  it("counts the guided setup's own seven steps, as the setup does", () => {
    // Every combination of done steps: Home's count and first step left agree with the setup's.
    for (let mask = 0; mask < 2 ** STEPS.length; mask++) {
      const progress = Object.fromEntries(STEPS.map((s, i) => [s.key, Boolean(mask & (1 << i))])) as unknown as Progress;
      const setup = guidedSetup(progress);
      expect(setup.total).toBe(STEPS.length);
      expect(setup.left).toBe(stepsLeft(progress));
      expect(setup.done + setup.left).toBe(STEPS.length);
      expect(setup.next).toBe(STEPS.find((s) => !progress[s.key])?.key ?? null);
    }
  });

  it("says the same number as the setup for a business half-way through", () => {
    // T2-01: goals, competitors and ads given in the setup.
    const progress = progressOf({
      profile: null,
      objectives: [{}, {}, {}],
      competitors: [{}],
      adAccounts: [{}],
      accounts: [],
    });
    const setup = guidedSetup(progress);
    expect(setup).toEqual({ done: 3, total: 7, left: 4, next: "start" });
    expect(setupSummary(setup)).toBe("4 of 7 setup steps left. Pick up where you left off whenever you like.");
    expect(setupSummary(guidedSetup(none))).toBe("7 short setup steps, then your AI team can start planning for you.");
    const all = Object.fromEntries(STEPS.map((s) => [s.key, true])) as unknown as Progress;
    expect(setupSummary(guidedSetup(all))).toMatch(/^Good to see you/);
  });

  it("counts a company profile as done on the setup's rule, not because a website was given", () => {
    const websiteOnly = things({ profile: { content: { business_category: null } } })[0]!;
    expect(websiteOnly).toMatchObject({ key: "profile", done: false, started: true });
    expect(websiteOnly.detail).not.toMatch(/version/);
    expect(things({ profile: { content: { business_category: "Travel agency" } } })[0]).toMatchObject({ done: true, detail: "Saved" });
    expect(things()[0]).toMatchObject({ done: false, started: false, detail: "Not started" });
  });

  it("says Continue for what is begun, and never shows version numbers", () => {
    const list = things({ objectives: [{ missing: ["target"] }, { missing: [] }], weights: { version: 3 } });
    const goals = list.find((t) => t.key === "goals")!;
    expect(goals).toMatchObject({ done: false, started: true, detail: "2 goals, 1 still without a target or limit" });
    expect(list.find((t) => t.key === "weights")).toMatchObject({ done: true, detail: "Saved" });
    for (const t of list) expect(t.detail).not.toMatch(/version/i);
  });

  it("counts statements waiting for approval with the approvals", () => {
    const claims = [{ status: "pending_approval" }, { status: "approved" }, { status: "pending_approval" }];
    expect(waitingCounts([], claims)).toEqual({ approvals: 0, statements: 2, total: 2 });
    expect(waitingCounts([{}], [])).toEqual({ approvals: 1, statements: 0, total: 1 });
    expect(waitingCounts(null, null)).toEqual({ approvals: null, statements: null, total: 0 });
  });
});
