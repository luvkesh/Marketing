import { describe, expect, it } from "vitest";

import { addDays } from "@/lib/calendar";
import { contentGaps, notShown, plannedFromCounts } from "@/lib/calendar-gaps";

const entry = (day: string, channel = "instagram", status = "planned") => ({
  planned_local: `${day}T10:00:00`,
  channel,
  status,
});

describe("gaps in the plan", () => {
  it("reports nothing for an empty calendar", () => {
    expect(contentGaps([], "2026-12-20")).toEqual({ runs: [], channels: [] });
    expect(contentGaps([entry("2026-12-21", "instagram", "cancelled")], "2026-12-20")).toEqual({ runs: [], channels: [] });
  });

  it("finds stretches of three or more empty days in the next two weeks", () => {
    const gaps = contentGaps([entry("2026-12-20"), entry("2026-12-22"), entry("2026-12-26"), entry("2027-01-02")], "2026-12-20");
    expect(gaps.runs).toEqual([
      { from: "2026-12-23", to: "2026-12-25", days: 3 },
      { from: "2026-12-27", to: "2027-01-01", days: 6 },
    ]);
  });

  it("counts a stretch that runs to the end of the two weeks", () => {
    const gaps = contentGaps([entry("2026-12-20")], "2026-12-20");
    expect(gaps.runs).toEqual([{ from: "2026-12-21", to: "2027-01-02", days: 13 }]);
  });

  it("does not count a cancelled entry as planned", () => {
    const gaps = contentGaps([entry("2026-12-19"), entry("2026-12-25", "instagram", "cancelled")], "2026-12-20");
    expect(gaps.runs).toEqual([{ from: "2026-12-20", to: "2027-01-02", days: 14 }]);
  });

  it("names a channel used in the last four weeks with nothing ahead", () => {
    const gaps = contentGaps(
      [entry("2026-12-10", "linkedin"), entry("2026-12-15", "linkedin"), entry("2026-11-01", "x"), entry("2026-12-18"), entry("2026-12-21")],
      "2026-12-20",
    );
    expect(gaps.channels).toEqual([{ channel: "linkedin", last: "2026-12-15" }]);
  });
});

describe("a calendar fuller than one list (t5-8)", () => {
  const count = (day: string, entries: number, channel = "instagram", status = "planned") => ({ day, channel, status, entries });

  it("works gaps out from the day counts, not from a capped list", () => {
    // Every day of the two weeks is busy: a list cut on the 20th would have reported a gap.
    const days = Array.from({ length: 14 }, (_, i) => count(addDays("2026-12-20", i), 50));
    expect(contentGaps(plannedFromCounts(days), "2026-12-20").runs).toEqual([]);
    expect(plannedFromCounts([count("2026-12-21", 2, "x", "cancelled")])).toEqual([
      { planned_local: "2026-12-21", status: "cancelled", channel: "x" },
    ]);
  });

  it("says nothing when every entry is shown", () => {
    expect(notShown([entry("2026-12-20")], [count("2026-12-20", 1)])).toBeNull();
  });

  it("says how many are left out, and on which days", () => {
    const shown = [entry("2026-12-20"), entry("2026-12-20"), entry("2026-12-21")];
    const days = [count("2026-12-20", 2), count("2026-12-21", 2), count("2026-12-21", 1, "youtube"), count("2026-12-22", 4)];
    expect(notShown(shown, days)).toEqual({ total: 9, shown: 3, perDay: { "2026-12-21": 2, "2026-12-22": 4 } });
  });
});
