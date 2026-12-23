import { describe, expect, it } from "vitest";

import { decisionNote, decisionOf, type GuidedSetup, setupSummary } from "@/lib/home";

const setup = (left: number, total: number): GuidedSetup =>
  ({ done: total - left, total, left, next: null, started: left < total });

describe("Home header and the AI's recent requests", () => {
  it("does not say the AI can start planning once it has planned", () => {
    expect(setupSummary(setup(7, 7))).toBe("7 short setup steps, then your AI team can start planning for you.");
    expect(setupSummary(setup(2, 7), true)).toBe(
      "Your AI team is already planning for you. 2 of 7 setup steps left would help it plan better.",
    );
    expect(setupSummary(setup(0, 7), true)).toMatch(/^Good to see you/);
  });

  it("shows an advise-only proposal as a suggestion, not as stopped", () => {
    const advisory = [{ code: "advisory_only", message: "L1 advisory: kept as a proposal, never executed" }];
    expect(decisionOf("deny", advisory)).toEqual({ label: "Suggested to you", tone: "info" });
    expect(decisionNote(advisory)).toBe("Your autonomy setting lets the AI only suggest this. A person decides what to do with it.");
    expect(decisionOf("deny", [{ code: "paused" }])).toEqual({ label: "Stopped", tone: "danger" });
    expect(decisionOf("deny")).toEqual({ label: "Stopped", tone: "danger" });
    expect(decisionOf("allow").label).toBe("Went ahead");
  });
});
