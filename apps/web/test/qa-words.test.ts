import { describe, expect, it } from "vitest";

import type { components } from "@mos/api-client";

import {
  FAILED_NOTE,
  FIX_NOTE,
  checkBadge,
  decisionNoteLabel,
  failedWithoutFindings,
  reviewBadge,
  reviewBy,
  scoreNote,
  teamRunNote,
  verdictWords,
  withoutRepeats,
} from "@/lib/qa-words";

type Check = components["schemas"]["QaCheckOut"];
type Review = components["schemas"]["QaReviewOut"];

const check = (over: Partial<Check>): Check => ({ check: "prohibited_terms", version: 1, outcome: "passed", findings: [], strengths: [], applied: true, ...over }) as Check;
const critic = (over: Partial<Check>): Check =>
  check({ check: "d5.content_critic", verdict: "pass", confidence: "high", score: 60, strictness: "moderate", strengths: ["Clear"], ...over });
const review = (over: Partial<Review>): Review =>
  ({
    id: "r1",
    subject_type: "master_content",
    content_brief_id: null,
    master_content_id: "m1",
    channel_adaptation_id: null,
    stage: "draft",
    outcome: "passed",
    checks: [check({})],
    check_versions: [],
    requested_by_type: "user",
    requested_by_id: "u1",
    agent_execution_id: null,
    created_at: "2026-12-22T10:00:00Z",
    ...over,
  }) as Review;

describe("Quality checks in plain words", () => {
  it("never shows a raw verdict", () => {
    expect(verdictWords("pass", "low")).toBe("Fits the brand (not sure)");
    expect(verdictWords("revise", "high")).toBe("Needs changes");
    expect(checkBadge(check({ check: "d5.brand_guardian", verdict: "pass", confidence: "low" }))).toEqual({
      label: "Fits the brand (not sure)",
      tone: "success",
    });
  });

  it("colours a score by the score, not by whether the version may go on", () => {
    expect(checkBadge(critic({ score: 30 }))).toEqual({ label: "30 / 100", tone: "danger" });
    expect(checkBadge(critic({ score: 80 }))).toEqual({ label: "80 / 100", tone: "warning" });
    expect(checkBadge(critic({ score: 92 }))).toEqual({ label: "92 / 100", tone: "success" });
  });

  it("treats a zero with nothing said as no score (missing is not zero)", () => {
    const empty = critic({ score: 0, strengths: [], findings: [] });
    expect(checkBadge(empty)).toEqual({ label: "No score", tone: "neutral" });
    expect(scoreNote(empty, "Needs work")).toBe("The review gave no score.");
    expect(reviewBadge(review({ stage: "final", checks: [empty] })).label).toBe("Advice only");
  });

  it("says a person's low-scored work goes on as advice, never Passed", () => {
    const low = critic({ score: 40 });
    expect(reviewBadge(review({ stage: "final", checks: [low] }))).toEqual({ label: "Advice only", tone: "warning" });
    expect(scoreNote(low, "Needs work")).toMatch(/goes on to approval with this score/);
    expect(reviewBadge(review({ stage: "final", checks: [critic({ score: 90 })] }))).toEqual({ label: "Passed", tone: "success" });
    expect(reviewBadge(review({ stage: "final", outcome: "failed", checks: [critic({ score: 90, outcome: "failed" })] })).label).toBe(
      "Did not pass",
    );
  });

  it("says why an AI review failed when it named nothing", () => {
    const strict = critic({ score: 70, strictness: "strict", outcome: "failed", strengths: ["Clear"] });
    expect(failedWithoutFindings(strict)).toBe(
      "It scored 70 out of 100, and your AI team's work needs 85 to pass. The review named nothing in particular: make it clearer and stronger.",
    );
    expect(failedWithoutFindings(critic({ verdict: "reject", outcome: "failed" }))).toMatch(/turned it down/);
    expect(failedWithoutFindings(critic({ score: 90 }))).toBeNull();
  });

  it("shows a check with nothing to look at as Nothing to check", () => {
    expect(checkBadge(check({ check: "logo_present", applied: false }))).toEqual({ label: "Nothing to check", tone: "neutral" });
    expect(checkBadge(check({ outcome: "failed" }))).toEqual({ label: "Did not pass", tone: "danger" });
  });

  it("names whose step ran the rule checks, and the AI team for its reviews", () => {
    expect(reviewBy(review({}), { u1: "Asha" })).toBe("run automatically for Asha");
    expect(reviewBy(review({}))).toBe("run automatically");
    expect(reviewBy(review({ stage: "final", requested_by_type: "agent" }))).toBe("by your AI team");
  });

  it("folds away rule checks run again with the same result", () => {
    const a = review({ id: "a" });
    const b = review({ id: "b" });
    const c = review({ id: "c", outcome: "failed", checks: [check({ outcome: "failed" })] });
    const ai = review({ id: "ai", stage: "final" });
    expect(withoutRepeats([b, ai, c], a).map((r) => r.id)).toEqual(["ai", "c"]);
  });

  it("says what the QA team's last run came to in one plain sentence", () => {
    expect(teamRunNote({ status: "done", reason: "the checks found problems: fix those first" })).toBe(
      "Your QA team did not review it: the rule checks found problems. Fix those first.",
    );
    expect(teamRunNote({ status: "failed", reason: "activity timed out" })).toBe("Your QA team could not finish their last review. Ask them again.");
    expect(teamRunNote({ status: "done", reason: null })).toBeNull();
  });

  it("does not call the system's own note a reviewer's", () => {
    expect(decisionNoteLabel(FAILED_NOTE)).toBe("Why it was replaced");
    expect(decisionNoteLabel("Shorter, please")).toBe("Reviewer's note");
    expect(decisionNoteLabel(FIX_NOTE)).toBe("Why it went back to draft");
    expect(decisionNoteLabel("Fixing what the QA team found")).toBe("Why it went back to draft");
  });
});
