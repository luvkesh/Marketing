import { describe, expect, it } from "vitest";

import { latestVersions, livePost, themesFor } from "@/lib/calendar-work";

describe("an entry's work", () => {
  it("shows the versions still counting, newest first, per channel", () => {
    const rows = [
      { id: "a1", version: 1, status: "superseded", key: "ig" },
      { id: "a2", version: 2, status: "approved", key: "ig" },
      { id: "b1", version: 1, status: "superseded", key: "x" },
      { id: "b2", version: 2, status: "superseded", key: "x" },
    ];
    expect(latestVersions(rows, (r) => r.key).map((r) => r.id)).toEqual(["a2", "b2"]);
    expect(livePost({ status: "cancelled" })).toBe(false);
    expect(livePost({ status: "published" })).toBe(true);
  });

  it("offers only the themes of the strategy covering the day (t1-11)", () => {
    const q1 = { start: "2027-01-01", end: "2027-03-31" };
    const april = { start: "2027-04-01", end: "2027-04-30" };
    const options = [
      { id: "hills", label: "Hill stations", ...q1 },
      { id: "weekend", label: "Weekend trips", ...q1 },
      { id: "trips", label: "Trips", ...april },
      { id: "hills", label: "Hill stations", ...april },
    ];
    expect(themesFor(options, "2027-03-30").map((o) => o.id)).toEqual(["hills", "weekend"]);
    expect(themesFor(options, "2027-04-02").map((o) => o.id)).toEqual(["trips", "hills"]);
    expect(themesFor(options, "2027-05-02")).toEqual([]);
    // An edit keeps its current theme; with no day yet, every theme once.
    expect(themesFor(options, "2027-05-02", "trips").map((o) => o.id)).toEqual(["trips"]);
    expect(themesFor(options, "").map((o) => o.id)).toEqual(["hills", "weekend", "trips"]);
  });
});
