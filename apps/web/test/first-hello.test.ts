import { describe, expect, it } from "vitest";

import {
  firstHelloByComment,
  firstHelloByReview,
  firstHelloDraft,
  firstHelloLine,
  firstHelloSummary,
  type FirstHelloLike,
} from "@/lib/community";

const today = { replied: 0, suggested: 0, handed_off: 0, skipped: 0 };

function state(over: Partial<FirstHelloLike>): FirstHelloLike {
  return {
    enabled: true,
    ready: true,
    channels: [{ channel: "instagram", level: 4, sends_alone: true }],
    today,
    ...over,
  };
}

describe("First Hello", () => {
  it("says what it does now, by the strictest channel", () => {
    expect(firstHelloSummary(state({ enabled: false })).tone).toBe("info");
    expect(firstHelloSummary(state({ channels: [] })).text).toMatch(
      /no connected account/,
    );
    expect(
      firstHelloSummary(
        state({ channels: [{ channel: "x", level: 1, sends_alone: false }] }),
      ).text,
    ).toMatch(/suggesting only/);
    const mixed = state({
      channels: [
        { channel: "instagram", level: 4, sends_alone: true },
        { channel: "facebook", level: 3, sends_alone: false },
      ],
    });
    expect(firstHelloSummary(mixed).text).toMatch(/with your approval/);
    const alone = firstHelloSummary(state({ today: { ...today, replied: 3 } }));
    expect(alone).toEqual({
      text: "On. It thanks people and answers simple questions on its own, and hands everything else to you. 3 replies in the last 24 hours.",
      tone: "success",
    });
  });

  it("says Answered only once the platform has the reply", () => {
    const a = { status: "replied" as const, reply_id: "r1", reason: null };
    expect(firstHelloLine(a, [{ id: "r1", status: "queued" }])?.text).toMatch(
      /not been sent yet/,
    );
    expect(
      firstHelloLine(a, [{ id: "r1", status: "awaiting_approval" }])?.tone,
    ).toBe("warning");
    expect(firstHelloLine(a, [{ id: "r1", status: "sent" }])).toEqual({
      text: "First Hello answered this comment.",
      tone: "success",
    });
    expect(
      firstHelloLine(a, [
        { id: "r1", status: "failed", reason: "A person answered first." },
      ])?.text,
    ).toBe("First Hello's reply was not sent: A person answered first.");
  });

  it("says why a comment was left to a person, and nothing for spam", () => {
    expect(
      firstHelloLine({
        status: "handed_off",
        reason: "An unhappy customer: a person answers.",
      })?.text,
    ).toBe(
      "First Hello left this to you: An unhappy customer: a person answers.",
    );
    expect(
      firstHelloLine({ status: "suggested", reason: "Level 1." })?.tone,
    ).toBe("accent");
    expect(firstHelloLine({ status: "skipped", reason: "Spam." })).toBeNull();
  });

  it("keeps the newest answer per comment", () => {
    const rows = [
      { comment_id: "c1", id: "new" },
      { comment_id: "c1", id: "old" },
    ];
    expect(firstHelloByComment(rows).get("c1")?.id).toBe("new");
  });

  it("speaks of reviews on the Reviews page", () => {
    expect(firstHelloSummary(state({ enabled: false }), "reviews").text).toBe(
      "Off. New reviews wait here for you.",
    );
    expect(firstHelloSummary(state({ channels: [] }), "reviews").text).toMatch(
      /listing or app/,
    );
    expect(firstHelloSummary(state({}), "reviews").text).toMatch(
      /thanks happy reviewers/,
    );
    const a = { status: "replied" as const, review_reply_id: "rr1" };
    expect(
      firstHelloLine(a, [{ id: "rr1", status: "sent" }], "review")?.text,
    ).toBe("First Hello answered this review.");
  });

  it("keeps the newest answer per review, and offers its words to start from", () => {
    const rows = [
      { review_id: "r1", comment_id: null, id: "new" },
      { review_id: "r1", comment_id: null, id: "old" },
      { review_id: null, comment_id: "c1", id: "comment" },
    ];
    expect(firstHelloByReview(rows).get("r1")?.id).toBe("new");
    expect(firstHelloByReview(rows).size).toBe(1);
    expect(firstHelloByComment(rows).get("c1")?.id).toBe("comment");
    expect(firstHelloDraft({ status: "suggested", answer: "Thank you!" })).toBe(
      "Thank you!",
    );
    expect(
      firstHelloDraft({ status: "handed_off", answer: "From 6 trips." }),
    ).toBe("From 6 trips.");
    expect(
      firstHelloDraft({ status: "replied", answer: "Thank you!" }),
    ).toBeUndefined();
  });
});
