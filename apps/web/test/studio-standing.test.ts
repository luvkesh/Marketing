import { describe, expect, it } from "vitest";

import { problemState } from "@/lib/form";
import { autoStage, dayAfter, isBareLink, topicFrom } from "@/lib/inspirations";
import { postMarks } from "@/lib/publishing";
import { plainZone } from "@/lib/sites";
import { plainFieldNames, qaStanding, versionBadge, versionListBadge } from "@/lib/studio";

describe("a version's standing with its checks (bug sweep)", () => {
  const at = (minute: number) => `2026-12-20T10:${String(minute).padStart(2, "0")}:00Z`;
  it("fails when the newest checks or the newest AI review did not pass", () => {
    expect(qaStanding([])).toBe("pending");
    expect(qaStanding([{ stage: "pre", outcome: "failed", created_at: at(1) }])).toBe("failed");
    // Newest first: a newer pass replaces an older failure.
    expect(
      qaStanding([
        { stage: "pre", outcome: "passed", created_at: at(2) },
        { stage: "pre", outcome: "failed", created_at: at(1) },
      ]),
    ).toBe("passed");
    expect(
      qaStanding([
        { stage: "final", outcome: "failed", created_at: at(3) },
        { stage: "pre", outcome: "passed", created_at: at(2) },
      ]),
    ).toBe("failed");
  });

  it("never says 'Being checked' for a version that failed", () => {
    expect(versionBadge("in_qa", "failed")).toEqual({ label: "Did not pass the checks", tone: "danger" });
    expect(versionBadge("in_qa", "passed").label).toBe("Checks passed, waiting for approval");
    expect(versionBadge("in_qa", "pending").label).toBe("Being checked");
    expect(versionBadge("approved", "passed").label).toBe("Approved");
  });
});

describe("refusals in plain words (bug sweep)", () => {
  it("names a format limit's fields as the editor does", () => {
    const error = {
      type: "about:blank",
      title: "over the format's limits",
      status: 422,
      code: "over_format_limit",
      detail: [
        { field: "media", rule: "Needs at least 1 media (0)" },
        { field: "media[0]", rule: "Type image/bmp not accepted" },
        { field: "text", rule: "Over 3,000 characters (3,001)" },
      ],
    };
    expect(problemState(plainFieldNames(error)).details).toEqual([
      "Pictures: Needs at least 1 media (0)",
      "Picture 1: Type image/bmp not accepted",
      "Text: Over 3,000 characters (3,001)",
    ]);
    const other = { type: "about:blank", title: "x", status: 409, code: "page_changed" };
    expect(plainFieldNames(other)).toBe(other);
  });

  it("names a protecting zone in words, not as a pattern", () => {
    const error = {
      type: "about:blank",
      title: "Checkout pages are never changed by the product.",
      status: 409,
      code: "protected_zone",
      detail: { zone: { kind: "path", pattern: "**/checkout/**", source: "default" } },
    };
    expect(problemState(plainZone(error)).details).toEqual(["Protected zone: every page under /checkout (always protected)"]);
    expect(plainZone(null)).toBeNull();
  });
});

describe("a post the AI team makes whose waiting version did not pass its checks", () => {
  it("says it needs a change instead of asking for an approval that would be refused", () => {
    expect(autoStage("brief_review")).toEqual({ label: "Brief to approve", tone: "warning", step: 1 });
    expect(autoStage("brief_review", true)).toEqual({ label: "Brief needs a change", tone: "danger", step: 1 });
    expect(autoStage("content_review", true).label).toBe("Post needs a change");
    expect(autoStage("post_review", true).label).toBe("Channel post needs a change");
    // Only a version waiting for a yes can fail its checks.
    expect(autoStage("content_writing", true)).toEqual({ label: "AI is writing", tone: "info", step: 2 });
    expect(autoStage("somewhere_new")).toEqual({ label: "somewhere_new", tone: "neutral", step: 0 });
  });
});

describe("an approved post that is already in Publishing", () => {
  it("says what Publishing says, not that it is ready to schedule", () => {
    const marks = postMarks([
      { calendar_entry_id: "e1", status: "awaiting_person" },
      { calendar_entry_id: "e2", status: "cancelled" },
    ]);
    expect(autoStage("ready", false, marks.get("e1"))).toEqual({ label: "To post by hand", tone: "warning", step: 5 });
    // A cancelled post is ready to schedule again.
    expect(autoStage("ready", false, marks.get("e2"))).toEqual({ label: "Ready to schedule", tone: "success", step: 5 });
    // An older post of the same calendar entry says nothing about a version still being made.
    expect(autoStage("post_review", false, marks.get("e1")).label).toBe("Channel post to approve");
  });
});

describe("the open version in the list of versions", () => {
  it("agrees with the page's header about its checks", () => {
    expect(versionListBadge("in_qa", "passed")).toEqual({ label: "Checks passed", tone: "info" });
    expect(versionListBadge("in_qa", "failed")).toEqual({ label: "Did not pass", tone: "danger" });
    expect(versionListBadge("in_qa", "pending").label).toBe("Being checked");
    expect(versionListBadge("approved", "passed").label).toBe(versionBadge("approved", "passed").label);
  });
});

describe("a post made from an inspiration", () => {
  it("tells a pasted link from an idea in words", () => {
    expect(isBareLink("https://www.instagram.com/reels/DgNN33vhvXY/")).toBe(true);
    expect(isBareLink("  www.example.com/a-post ")).toBe(true);
    expect(isBareLink("A GTA 6 style meme")).toBe(false);
    expect(isBareLink("Like https://example.com but ours")).toBe(false);
  });
  it("starts from the inspiration's words, never from a link", () => {
    expect(topicFrom({ title: "A christmas themed video", note: "the snow" })).toBe("A christmas themed video");
    expect(topicFrom({ title: "https://www.instagram.com/reels/DgNN33vhvXY/", note: "christmas theme" })).toBe("christmas theme");
    expect(topicFrom({ title: "https://www.instagram.com/reels/DgNN33vhvXY/", note: null })).toBe("");
    expect(topicFrom({ title: "x".repeat(400) })).toHaveLength(300);
  });
  it("plans it for the day after today, across a month and a year end", () => {
    expect(dayAfter("2026-12-22")).toBe("2026-12-23");
    expect(dayAfter("2026-12-31")).toBe("2027-01-01");
    expect(dayAfter("2028-02-28")).toBe("2028-02-29");
  });
});
