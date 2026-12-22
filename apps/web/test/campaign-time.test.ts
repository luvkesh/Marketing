import { describe, expect, it } from "vitest";

import { ART } from "@/lib/art";
import { CAMPAIGN_TYPES, campaignProblem, campaignTime, cancelledPostsLine, entryRanges, TYPE_ART } from "@/lib/campaigns";

const c = (start_date: string, end_date: string | null, status = "active") => ({ start_date, end_date, status }) as Parameters<typeof campaignTime>[0];

describe("campaignTime", () => {
  it("counts down to the start", () => {
    expect(campaignTime(c("2027-01-10", "2027-01-31", "planned"), "2027-01-02")).toEqual({ label: "Starts in 8 days", percent: 0 });
    expect(campaignTime(c("2027-01-03", null, "planned"), "2027-01-02")).toEqual({ label: "Starts in 1 day", percent: null });
  });
  it("says which day it is on, both ends included", () => {
    expect(campaignTime(c("2027-01-01", "2027-01-31"), "2027-01-01")).toEqual({ label: "Day 1 of 31", percent: 3 });
    expect(campaignTime(c("2027-01-01", "2027-01-31"), "2027-01-31")).toEqual({ label: "Day 31 of 31", percent: 100 });
    expect(campaignTime(c("2027-01-01", null), "2027-01-05")).toEqual({ label: "Day 5, open-ended", percent: null });
  });
  it("says when the dates are over or the campaign is finished", () => {
    expect(campaignTime(c("2027-01-01", "2027-01-31"), "2027-02-02")).toEqual({ label: "Dates ended 2 days ago", percent: 100 });
    expect(campaignTime(c("2027-01-01", "2027-01-31", "completed"), "2027-01-05")).toEqual({ label: "Finished", percent: null });
    expect(campaignTime(c("2027-01-01", "2027-01-31", "cancelled"), "2027-01-05")).toEqual({ label: "Cancelled", percent: null });
  });
});

describe("campaignTime before and after the start day", () => {
  it("says a campaign started early instead of counting down to its start", () => {
    expect(campaignTime(c("2026-12-25", "2027-02-12", "active"), "2026-12-22")).toEqual({
      label: "Started early · first day 25 Dec",
      percent: 0,
    });
  });
  it("says a planned campaign starts today on its first day (t2-9)", () => {
    expect(campaignTime(c("2026-12-22", "2027-01-31", "planned"), "2026-12-22")).toEqual({
      label: "Starts today: press Start to run it",
      percent: 0,
    });
  });
  it("asks to start a planned campaign whose start day has passed, with no progress bar", () => {
    expect(campaignTime(c("2026-12-01", "2027-01-31", "planned"), "2026-12-22")).toEqual({
      label: "Its start day has passed: press Start to run it",
      percent: null,
    });
    expect(campaignTime(c("2026-11-01", "2026-11-30", "planned"), "2026-12-22")).toEqual({
      label: "Its dates have passed and it was never started",
      percent: null,
    });
  });
});

describe("TYPE_ART", () => {
  it("has a picture from the set for every kind of campaign", () => {
    for (const t of CAMPAIGN_TYPES) expect(ART).toContain(TYPE_ART[t.value]);
  });
});

describe("cancelling a campaign's posts", () => {
  it("reads the calendar in ranges it allows", () => {
    expect(entryRanges("2027-01-01", "2027-01-31")).toEqual([{ from: "2027-01-01", to: "2027-01-31" }]);
    const long = entryRanges("2027-01-01", "2028-12-31");
    expect(long).toHaveLength(2);
    expect(long[0]).toEqual({ from: "2027-01-01", to: "2028-02-04" });
    expect(long[1]).toEqual({ from: "2028-02-05", to: "2028-12-31" });
    expect(entryRanges("2027-01-01", null)).toHaveLength(5);
  });

  it("says what happened to the posts", () => {
    expect(cancelledPostsLine({ cancelled: 3, failed: 0, kept: 1, left: 0 })).toBe(
      "3 posts on the Calendar cancelled too. 1 post in production or ready stays as it is.",
    );
    expect(cancelledPostsLine({ cancelled: 0, failed: 0, kept: 0, left: 2 })).toBe("2 posts still planned on the Calendar.");
    expect(cancelledPostsLine({ cancelled: 0, failed: 1, kept: 0, left: 0 })).toBe("1 post could not be cancelled: cancel it on the Calendar.");
    expect(cancelledPostsLine({ cancelled: 0, failed: 0, kept: 0, left: 0 })).toBe("It had no posts waiting on the Calendar.");
  });
});

describe("campaignProblem", () => {
  it("names the parent's dates when a sub-campaign does not fit inside them", () => {
    const error = {
      status: 422,
      code: "outside_parent_dates",
      title: "a campaign runs inside its parent's dates",
      detail: { start_date: "2027-01-01", end_date: "2027-06-30", name: "World Cup 2027 season" },
    };
    expect(campaignProblem(error).error).toBe("A sub-campaign must run inside 1 Jan 2027 to 30 Jun 2027, the dates of World Cup 2027 season.");
  });
  it("names each post new dates would leave outside (t2-2)", () => {
    const error = {
      status: 422,
      code: "posts_outside_dates",
      title: "2 posts are planned outside these dates (28 Mar 2027 to 30 Mar 2027): move or cancel them on the Calendar first, or choose dates that hold every post",
      detail: [
        { id: "a", topic: "Match day: before MI vs CSK", day: "2027-03-28" },
        { id: "b", topic: "Match day: before RCB vs KKR", day: "2027-03-30" },
      ],
    };
    const state = campaignProblem(error);
    expect(state.error).toMatch(/^2 posts are planned outside these dates/);
    expect(state.details).toEqual(["28 Mar 2027: Match day: before MI vs CSK", "30 Mar 2027: Match day: before RCB vs KKR"]);
  });
});

describe("a campaign that leaves the list (R1-09)", () => {
  it("says on the page what happened, from the address the action sends it to", async () => {
    const { emptyView, finishedMessage, finishedQuery } = await import("@/lib/campaigns");
    const query = Object.fromEntries(
      new URLSearchParams(finishedQuery("Diwali", "cancelled", { cancelled: 8, failed: 0, kept: 0, left: 0 })),
    );
    expect(finishedMessage(query)).toBe('"Diwali" is cancelled. It is under Finished. 8 posts on the Calendar cancelled too.');
    expect(finishedMessage(Object.fromEntries(new URLSearchParams(finishedQuery("Q1", "completed"))))).toBe(
      '"Q1" is completed. It is under Finished.',
    );
    expect(finishedMessage({ done: "cancelled", posts: "-3" })).toBe(
      "The campaign is cancelled. It is under Finished. It had no posts waiting on the Calendar.",
    );
    expect(finishedMessage({})).toBeNull();
    expect(emptyView("running", 1).title).toBe("Nothing running or planned");
    expect(emptyView("running", 0).title).toBe("No campaigns yet");
    expect(emptyView("finished", 3).title).toBe("Nothing finished yet");
  });
});
