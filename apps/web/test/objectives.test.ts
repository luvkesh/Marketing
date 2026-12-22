import { describe, expect, it } from "vitest";

import { scanLabel, versionLabel } from "@/lib/assets";
import { byName, defaultTimeframe, goalDateBounds, targetValue } from "@/lib/objectives";

describe("goal targets as people read them", () => {
  it("drops stored padding without rounding", () => {
    expect(targetValue("2.500000", "percent", null)).toBe("2.5%");
    expect(targetValue("40.000000", "count", null)).toBe("40");
    expect(targetValue("0.125", "ratio", null)).toBe("0.125×");
  });
  it("shows money in its currency", () => {
    expect(targetValue("1000.000000", "currency", "INR")).toBe("₹1,000");
  });
  it("leaves whole numbers that end in zero alone", () => {
    expect(targetValue("900", "count", null)).toBe("900");
  });
});

describe("a new goal's default dates", () => {
  it("run a year from today, so a goal added in December is not already over", () => {
    expect(defaultTimeframe("2026-12-19")).toEqual({ start: "2026-12-19", end: "2027-12-18" });
    expect(defaultTimeframe("2027-01-01")).toEqual({ start: "2027-01-01", end: "2027-12-31" });
  });
});

describe("lists people pick from", () => {
  it("puts KPIs in name order", () => {
    expect(byName([{ name: "Website sessions" }, { name: "Ad spend" }, { name: "Click-through rate" }]).map((k) => k.name)).toEqual([
      "Ad spend",
      "Click-through rate",
      "Website sessions",
    ]);
  });
});

describe("file checks in plain words", () => {
  it("names each state", () => {
    expect(versionLabel("stored")).toBe("Checked and saved");
    expect(versionLabel("something_new")).toBe("Something new");
    expect(scanLabel("not_scanned")).toBe("Not virus-scanned: no virus check is set up");
    // A kept file that was never scanned does not say "Checked" alone (t5 B5).
    expect(versionLabel("stored", "not_scanned")).toBe("Saved, not virus-scanned");
    expect(versionLabel("stored", "clean")).toBe("Checked and saved");
    expect(scanLabel("clean")).toBe("Virus scan: clean");
  });
});

describe("goalDateBounds (bug sweep)", () => {
  it("offers goal dates within ten years of today", () => {
    expect(goalDateBounds("2026-12-20")).toEqual({ min: "2016-01-01", max: "2036-12-31" });
  });
});
