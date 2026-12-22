import { describe, expect, it } from "vitest";

import { KPI_WORDS, kpiName, resultsName } from "@/lib/kpi-names";

describe("one name per number (T1-27)", () => {
  it("calls a number the same everywhere: the goal picker, the calendar, campaigns and Results", () => {
    expect(kpiName("er_reach", "Engagement rate by reach")).toBe("Likes, comments and shares per person");
    for (const key of [...Object.keys(KPI_WORDS), "made_up_number"]) {
      expect(kpiName(key, "Registry name")).toBe(resultsName(key, "Registry name"));
    }
  });

  it("gives every number its own name, so the search ones can be told apart", () => {
    const names = Object.values(KPI_WORDS).map((w) => w.plain);
    expect(new Set(names).size).toBe(names.length);
    expect(
      ["avg_search_position", "page_search_position", "search_query_position", "query_page_position"].map((k) => kpiName(k)),
    ).toEqual([
      "Place in Google, whole site",
      "Place in Google, one page",
      "Place in Google, one search",
      "Place in Google, one page for one search",
    ]);
  });
});
