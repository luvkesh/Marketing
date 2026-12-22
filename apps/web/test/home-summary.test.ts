import { describe, expect, it } from "vitest";

import { decisionNote, decisionOf, setupSummary, type SetupStep } from "@/lib/home";

const step = (done: boolean): SetupStep => ({ key: "k", label: "l", done, detail: "", segment: "s" });

describe("Home header and the AI's recent requests", () => {
  it("does not say the AI can start planning once it has planned", () => {
    expect(setupSummary([step(false), step(true)])).toBe("1 setup step left, then your AI team can start planning for you.");
    expect(setupSummary([step(false), step(false)], true)).toBe(
      "Your AI team is already planning for you. 2 setup steps left would help it plan better.",
    );
    expect(setupSummary([step(true)], true)).toMatch(/^Good to see you/);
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
