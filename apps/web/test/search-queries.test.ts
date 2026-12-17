import { describe, expect, it } from "vitest";

import { brandedLabel, defaultPeriod, periodOf, sourceTitle, totalsLine } from "@/lib/search-queries";

describe("search query reports", () => {
  it("writes totals with Indian digit grouping and leaves out rates without impressions", () => {
    expect(totalsLine({ queries: 5, clicks: 67, impressions: 120000, ctr: "0.06", position: "5.3" })).toBe(
      "5 searches · 67 clicks · 1,20,000 times shown · 0.06% clicked · place 5.3 in results",
    );
    expect(totalsLine({ queries: 1, clicks: 0, impressions: 0, ctr: null, position: null })).toBe(
      "1 search · 0 clicks · 0 times shown",
    );
  });

  it("says the branded split is unavailable without terms, never zero", () => {
    expect(totalsLine(null)).toBe("Not available: add your name as people search it first.");
    expect(brandedLabel(null)).toBe("Not sorted");
    expect(brandedLabel(true)).toBe("Your name");
    expect(brandedLabel(false)).toBe("Other");
  });

  it("titles a report as research does", () => {
    const r = { period_start: "2026-10-01", period_end: "2026-10-03" };
    expect(periodOf(r)).toBe("2026-10-01 to 2026-10-03");
    expect(sourceTitle(r)).toBe("Search queries, 2026-10-01 to 2026-10-03");
  });

  it("defaults to the 28 days ending four days ago", () => {
    expect(defaultPeriod(new Date("2026-12-14T20:00:00Z"))).toEqual({ start: "2026-11-13", end: "2026-12-10" });
    expect(defaultPeriod(new Date("2027-01-02T01:00:00Z"))).toEqual({ start: "2026-12-02", end: "2026-12-29" });
  });
});
