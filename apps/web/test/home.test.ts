import { describe, expect, it } from "vitest";

import { firstPostDue, guidedSetup, nextThings, quietWaitingLine, retryWebsite, setupSummary, waitingCounts, waitingStatements } from "@/lib/home";
import { progressOf, setupProgress, stepsLeft } from "@/lib/onboarding";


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
  it("shows the setup page's own count, from the same rule", () => {
    const input = { profile: null, objectives: [{}, {}, {}], competitors: [{}], adAccounts: [{}], accounts: [] };
    const progress = setupProgress(input);
    const setup = guidedSetup(progress);
    // T2-01: goals, competitors and ads given in the setup. Your ads is optional, so it is not counted.
    expect(setup).toEqual({ done: progress.total - progress.left, total: progress.total, left: progress.left, next: "start", started: true });
    expect(setup.left).toBe(stepsLeft(progressOf(input)));
    expect(setupSummary(setup)).toBe(`${setup.left} of ${setup.total} setup steps left. Pick up where you left off whenever you like.`);
    const none = guidedSetup(setupProgress({ profile: null, objectives: [], competitors: [], adAccounts: [], accounts: [] }));
    expect(none.started).toBe(false);
    expect(setupSummary(none)).toBe(`${none.total} short setup steps, then your AI team can start planning for you.`);
    const all = guidedSetup({ ...progress, left: 0, next: "done" });
    expect(all.next).toBeNull();
    expect(setupSummary(all)).toMatch(/^Good to see you/);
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
    const claims = [
      { status: "pending_approval", you_may_decide: true },
      { status: "approved", you_may_decide: true },
      { status: "pending_approval", you_may_decide: true },
    ];
    expect(waitingCounts([], claims)).toEqual({ approvals: 0, statements: 2, drafts: 0, changes: 0, total: 2 });
    expect(waitingCounts([{}], [])).toEqual({ approvals: 1, statements: 0, drafts: 0, changes: 0, total: 1 });
    expect(waitingCounts(null, null)).toEqual({ approvals: null, statements: null, drafts: 0, changes: 0, total: 0 });
  });

  it("leaves out statements the person cannot decide, such as ones they wrote (V1-N3)", () => {
    const claims = [
      { status: "pending_approval", you_may_decide: false },
      { status: "pending_approval", you_may_decide: true },
    ];
    expect(waitingCounts([], claims)).toEqual({ approvals: 0, statements: 1, drafts: 0, changes: 0, total: 1 });
    expect(waitingCounts([], [claims[0]!])).toEqual({ approvals: 0, statements: 0, drafts: 0, changes: 0, total: 0 });
  });

  it("counts a statement the only approver wrote and may approve themselves (ADR-030)", () => {
    const claims = [
      { status: "pending_approval", you_may_decide: false, you_may_self_approve: true },
      { status: "approved", you_may_decide: false, you_may_self_approve: false },
    ];
    expect(waitingCounts([], claims)).toEqual({ approvals: 0, statements: 1, drafts: 0, changes: 0, total: 1 });
  });
});

describe("Home's Try again after a failed read (V1-N1)", () => {
  it("reads the business's website now, not the failed old address", () => {
    expect(retryWebsite("aertrip.in", "aertrip.com")).toEqual({ website: "aertrip.in", changed: true });
  });
  it("is the same read when the website did not change", () => {
    expect(retryWebsite("aertrip.com", "aertrip.com")).toEqual({ website: "aertrip.com", changed: false });
    expect(retryWebsite("https://www.aertrip.com/", "aertrip.com").changed).toBe(false);
  });
  it("falls back to the last read's address when no website is saved", () => {
    expect(retryWebsite(null, "aertrip.com")).toEqual({ website: "aertrip.com", changed: false });
    expect(retryWebsite("  ", "aertrip.com")).toEqual({ website: "aertrip.com", changed: false });
  });

  it("counts Studio drafts waiting for the person's review with the rest", () => {
    expect(waitingCounts([], [], [{}, {}])).toEqual({ approvals: 0, statements: 0, drafts: 2, changes: 0, total: 2 });
    expect(waitingCounts([{}], [], null)).toEqual({ approvals: 1, statements: 0, drafts: null, changes: 0, total: 1 });
    // Website changes this person may approve count too (W2-12); unread is null, not zero.
    expect(waitingCounts([], [], [], [{}])).toEqual({ approvals: 0, statements: 0, drafts: 0, changes: 1, total: 1 });
    expect(waitingCounts([], [], [], null)).toEqual({ approvals: 0, statements: 0, drafts: 0, changes: null, total: 0 });
  });
});

describe("statements listed on Approvals (t5-07)", () => {
  it("lists the statements Home counts: waiting ones this person may decide, or approve alone", () => {
    const claims = [
      { id: "a", status: "pending_approval", you_may_decide: true },
      { id: "b", status: "pending_approval", you_may_decide: false },
      { id: "c", status: "pending_approval", you_may_decide: false, you_may_self_approve: true },
      { id: "d", status: "approved", you_may_decide: true },
    ];
    expect(waitingStatements(claims).map((c) => c.id)).toEqual(["a", "c"]);
    expect(waitingCounts([], claims).statements).toBe(2);
  });

  it("says all clear only when nothing below needs a look either (t3 round two)", () => {
    expect(quietWaitingLine(0)).toBe("All clear. Nothing needs you right now.");
    // A post to put up by hand waits for a person: the tile must not say all clear above it.
    expect(quietWaitingLine(1)).toBe("Nothing to approve. 1 thing below needs a look.");
    expect(quietWaitingLine(3)).toBe("Nothing to approve. 3 things below need a look.");
  });

  it("offers the first post only to a maker, for a brand with no post yet, never on a failed read", () => {
    expect(firstPostDue({ canCreate: true, briefs: [], publications: [] })).toBe(true);
    expect(firstPostDue({ canCreate: false, briefs: [], publications: [] })).toBe(false);
    expect(firstPostDue({ canCreate: true, briefs: [{}], publications: [] })).toBe(false);
    expect(firstPostDue({ canCreate: true, briefs: [], publications: [{}] })).toBe(false);
    expect(firstPostDue({ canCreate: true, briefs: null, publications: [] })).toBe(false);
  });
});
