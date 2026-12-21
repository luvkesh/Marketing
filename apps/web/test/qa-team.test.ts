import { describe, expect, it } from "vitest";

import { checkArt } from "@/lib/art";
import { checkLabel, currentReviews, qaStanding, scoreWords } from "@/lib/studio";

const ai = (id: number, check: string, outcome = "passed") => ({
  id,
  stage: "final",
  outcome,
  created_at: String(id),
  checks: [{ check }],
});

describe("the QA team in the Studio (Q.1)", () => {
  it("keeps the newest review of each reviewer, in the team's order", () => {
    const reviews = [
      ai(5, "d5.content_critic"),
      ai(4, "d5.brand_guardian"),
      { id: 3, stage: "draft", outcome: "passed", created_at: "3" },
      ai(2, "d5.content_critic", "failed"),
    ];
    const { checks, team, older } = currentReviews(reviews);
    expect([checks?.id, team.map((r) => r.id), older.map((r) => r.id)]).toEqual([3, [4, 5], [2]]);
  });

  it("fails when any reviewer's newest review failed", () => {
    const passedChecks = { stage: "draft", outcome: "passed", created_at: "1" };
    expect(qaStanding([ai(3, "d5.content_critic", "failed"), ai(2, "d5.brand_guardian"), passedChecks])).toBe("failed");
    expect(qaStanding([ai(3, "d5.brand_guardian", "failed"), ai(2, "d5.content_critic"), passedChecks])).toBe("failed");
    expect(qaStanding([ai(3, "d5.content_critic"), ai(2, "d5.brand_guardian"), passedChecks])).toBe("passed");
  });

  it("names each reviewer and its score in plain words", () => {
    expect(checkLabel({ check: "d5.content_critic", verdict: "pass" })).toBe("AI content review");
    expect(checkLabel({ check: "d5.brand_guardian", verdict: "pass" })).toBe("AI brand review");
    expect(checkArt({ check: "d5.content_critic", verdict: "pass" })).toBe("notebook-pen");
    expect([scoreWords(95), scoreWords(80), scoreWords(60)]).toEqual(["Ready to publish", "Good, needs polish", "Needs work"]);
  });
});
