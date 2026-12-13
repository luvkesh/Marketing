import { describe, expect, it } from "vitest";

import { every, freshnessDetail, freshnessOf, FRESHNESS_TONE, staleSources, staleWarning } from "@/lib/freshness";

const when = (iso: string) => iso.slice(0, 16).replace("T", " ");
const base = {
  name: "Meta export",
  freshness: "fresh",
  freshness_sla_hours: 24,
  last_synced_at: "2026-12-12T09:00:00Z",
  stale_since: null,
};

describe("freshness helpers", () => {
  it("never presents an unknown state as current", () => {
    expect(freshnessOf("fresh")).toBe("fresh");
    expect(freshnessOf("something_new")).toBe("stale");
    expect(FRESHNESS_TONE.stale).toBe("warning");
    expect(FRESHNESS_TONE.never_synced).toBe("warning");
  });

  it("says how often a source should sync", () => {
    expect([every(1), every(24), every(36), every(48), every(168)]).toEqual([
      "1 hour",
      "24 hours",
      "36 hours",
      "2 days",
      "7 days",
    ]);
  });

  it("describes each state", () => {
    expect(freshnessDetail(base, when)).toBe("Last synced 2026-12-12 09:00; it should sync at least every 24 hours.");
    expect(freshnessDetail({ ...base, freshness: "stale", stale_since: "2026-12-13T09:00:00Z" }, when)).toBe(
      "Last synced 2026-12-12 09:00; it should sync at least every 24 hours. It has been stale since 2026-12-13 09:00.",
    );
    expect(freshnessDetail({ ...base, freshness: "never_synced", last_synced_at: null }, when)).toBe(
      "No successful sync yet.",
    );
    expect(freshnessDetail({ ...base, freshness: "no_sla", freshness_sla_hours: null }, when)).toBe(
      "Last synced 2026-12-12 09:00. No freshness target is set.",
    );
  });

  it("warns about values fed by stale sources", () => {
    const sources = [
      { ...base, name: "GA4", freshness: "stale" },
      base,
      { ...base, name: "Meta", freshness: "stale" },
    ];
    expect(staleSources(sources)).toEqual(["GA4", "Meta"]);
    expect(staleWarning([])).toBeNull();
    expect(staleWarning(["GA4"])).toBe(
      "GA4 has not synced within the freshness target, so this value may be out of date.",
    );
    expect(staleWarning(["GA4", "Meta", "Search Console"])).toBe(
      "GA4, Meta and Search Console have not synced within the freshness target, so this value may be out of date.",
    );
  });
});
