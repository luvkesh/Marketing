import { describe, expect, it } from "vitest";

import { approvedMessage, approveMonthLabel, monthOf, postKind, postWhen, readyMonths, reviewMonth, splitMonth } from "../lib/month-review";

const post = (id: string, stage: string, planned: string | null, extra: object = {}) => ({
  id,
  stage,
  planned_local: planned,
  adaptation_id: stage === "post_review" ? `a-${id}` : null,
  ...extra,
});

describe("month review", () => {
  it("reads the month of a planned time and of the address", () => {
    expect(monthOf("2027-01-14T09:00:00")).toBe("2027-01");
    expect(monthOf(null)).toBeNull();
    expect(reviewMonth("2027-01")).toBe("2027-01");
    expect(reviewMonth("2027-13")).toBeNull();
    expect(reviewMonth("jan")).toBeNull();
  });

  it("keeps the month's posts in order and splits off those not ready", () => {
    const { ready, waiting } = splitMonth(
      [
        post("b", "post_review", "2027-01-20T09:00:00"),
        post("a", "post_review", "2027-01-05T09:00:00"),
        post("c", "post_review", "2027-01-06T09:00:00", { checks_failed: true }),
        post("d", "content_writing", "2027-01-07T09:00:00"),
        post("e", "post_review", "2027-02-01T09:00:00"),
      ],
      "2027-01",
    );
    expect(ready.map((p) => p.id)).toEqual(["a", "b"]);
    expect(waiting.map((p) => p.id)).toEqual(["c", "d"]);
  });

  it("lists the months with posts ready", () => {
    const posts = [
      post("a", "post_review", "2027-02-05T09:00:00"),
      post("b", "post_review", "2027-01-05T09:00:00"),
      post("c", "brief_review", "2027-03-05T09:00:00"),
    ];
    expect(readyMonths(posts)).toEqual([
      { month: "2027-01", count: 1 },
      { month: "2027-02", count: 1 },
    ]);
  });

  it("says how many a click covers and what it did", () => {
    expect(approveMonthLabel(1)).toBe("Approve 1 post");
    expect(approveMonthLabel(27)).toBe("Approve 27 posts");
    expect(approvedMessage(3, 0)).toBe("3 posts approved.");
    expect(approvedMessage(0, 1)).toBe('No post was approved. 1 left out: it is listed under "Needs something first" with why.');
  });
});

describe("post day and kind", () => {
  it("writes the day as the calendar does, and the channel by its own name", () => {
    expect(postWhen("2027-01-02T10:00:00")).toBe("Sat, 2 Jan, 10:00");
    expect(postKind("instagram", "carousel")).toBe("Instagram carousel");
    expect(postKind("facebook", null)).toBe("Facebook");
  });
});

describe("approved posts", () => {
  it("keeps approved posts out of the needs-something list", () => {
    const split = splitMonth([post("a", "ready", "2027-01-02T10:00:00", { adaptation_id: "x" }), post("b", "brief_review", "2027-01-03T10:00:00")], "2027-01");
    expect(split.approved.map((p) => p.id)).toEqual(["a"]);
    expect(split.waiting.map((p) => p.id)).toEqual(["b"]);
    expect(split.ready).toEqual([]);
  });
});
