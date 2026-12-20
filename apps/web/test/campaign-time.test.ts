import { describe, expect, it } from "vitest";

import { ART } from "@/lib/art";
import { CAMPAIGN_TYPES, campaignTime, TYPE_ART } from "@/lib/campaigns";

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

describe("TYPE_ART", () => {
  it("has a picture from the set for every kind of campaign", () => {
    for (const t of CAMPAIGN_TYPES) expect(ART).toContain(TYPE_ART[t.value]);
  });
});
