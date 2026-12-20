import { describe, expect, it } from "vitest";

import { contentGaps } from "@/lib/calendar-gaps";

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
