import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { hrefFor, matchCount, matchPages, shortcutLabel, step, toResults } from "@/lib/palette";

const base = "/o/org/b/brand";

describe("command palette", () => {
  it("leads each kind of record to the page that lists it", () => {
    expect(hrefFor(base, "product")).toBe(`${base}/catalog`);
    expect(hrefFor(base, "market")).toBe(`${base}/catalog`);
    expect(hrefFor(base, "fact")).toBe(`${base}/knowledge/facts`);
    expect(hrefFor(base, "document")).toBe(`${base}/knowledge`);
    const [result] = toResults(base, [
      { kind: "objective", id: "1", title: "Grow bookings", detail: null, status: "active" },
    ]);
    expect(result?.href).toBe(`${base}/objectives`);
  });

  it("matches pages on every word typed", () => {
    expect(matchPages(NAV, "")).toHaveLength(NAV.length);
    expect(matchPages(NAV, "pause").map((i) => i.label)).toEqual(["Pause switches"]);
    expect(matchPages(NAV, "brand guide").map((i) => i.label)).toEqual(["Brand guidelines"]);
    expect(matchPages(NAV, "nothing like this")).toEqual([]);
  });

  it("says how many records match", () => {
    expect([0, 1, 3].map(matchCount)).toEqual(["No records match", "1 record matches", "3 records match"]);
  });

  it("names the shortcut for the platform", () => {
    expect(shortcutLabel("MacIntel")).toBe("⌘K");
    expect(shortcutLabel("Win32")).toBe("Ctrl K");
  });

  it("moves the highlight with wrapping", () => {
    expect(step(-1, 3, 1)).toBe(0);
    expect(step(-1, 3, -1)).toBe(2);
    expect(step(2, 3, 1)).toBe(0);
    expect(step(0, 3, -1)).toBe(2);
    expect(step(0, 0, 1)).toBe(-1);
  });
});
