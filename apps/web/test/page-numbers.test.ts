import { describe, expect, it } from "vitest";

import { dayLabel, offered, trackedText, windowLabel, windowValue } from "@/lib/page-numbers";

const value = (over: Partial<Parameters<typeof windowValue>[0]> = {}) => ({
  status: "ok" as const,
  value: "1240",
  unit: "count",
  currency: null,
  reason: null,
  provisional: false,
  ...over,
});

const account = (id: string, tracked: string[] = []) => ({
  id,
  platform: "simulated_search_console",
  display_name: id,
  channel: "organic_search",
  status: "connected",
  data_realm: "demo",
  tracked_urls: tracked,
  max_tracked: 25,
});

describe("page numbers", () => {
  it("names calendar days and windows without moving them across time zones", () => {
    expect(dayLabel("2026-11-04")).toBe("4 Nov 2026");
    expect(windowLabel({ start: "2026-10-07", end: "2026-11-03" })).toBe("7 Oct 2026 to 3 Nov 2026");
    expect(windowLabel(null)).toBe("");
  });

  it("shows a window's value in its unit, or why there is none", () => {
    expect(windowValue(value())).toEqual({ text: "1,240", available: true });
    expect(windowValue(value({ value: "3.25", unit: "percent" }))).toEqual({ text: "3.25%", available: true });
    expect(windowValue(value({ provisional: true })).text).toBe("1,240 (may still change)");
    expect(
      windowValue(value({ status: "unavailable", value: null, reason: "Read for 14 of 28 days." })),
    ).toEqual({ text: "Read for 14 of 28 days.", available: false });
  });

  it("never shows the engine's input keys for a missing number", () => {
    const missing = (reason: string | null) => windowValue(value({ status: "unavailable", value: null, reason }));
    expect(missing("missing input: page_clicks (1 of 28 rows)")).toEqual({
      text: "Not enough data yet: 1 of these 28 days has no numbers.",
      available: false,
    });
    expect(missing("missing input: page_position_impressions (3 of 28 rows)").text).toBe(
      "Not enough data yet: 3 of these 28 days have no numbers.",
    );
    expect(missing("page_ctr is not additive across periods or entities; use the source's total")).toEqual({
      text: "Not available for these days.",
      available: false,
    });
    expect(missing("no data for this scope and period").text).toBe("No readings for these days.");
    expect(missing(null).text).toBe("Not available.");
  });

  it("counts the pages an account reads", () => {
    expect(trackedText(account("a", ["https://x.example/"]))).toBe("Reads 1 of 25 pages.");
  });

  it("offers the linked accounts first, then the others, each once", () => {
    const linked = account("linked");
    const other = account("other");
    const found = { site_id: "s", accounts: [linked], choices: [other, linked], max_accounts: 4 };
    expect(offered(found).map((o) => [o.account.id, o.linked])).toEqual([
      ["linked", true],
      ["other", false],
    ]);
  });
});
