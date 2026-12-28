import { describe, expect, it } from "vitest";

import { bookingProblem, byDay, clockLabel, hoursFrom, isBookToken } from "@/lib/booking";

describe("booking helpers", () => {
  it("reads one span a day, empty days closed", () => {
    const form: Record<string, string> = { from_1: "10:00", to_1: "18:00" };
    const read = hoursFrom((n) => form[n] ?? "");
    expect(read).toEqual({ hours: { "1": [["10:00", "18:00"]], "2": [], "3": [], "4": [], "5": [], "6": [], "7": [] } });
  });

  it("refuses half a day and an end before the start", () => {
    expect(hoursFrom((n) => (n === "from_2" ? "09:00" : ""))).toEqual({ error: "Tuesday: give both times, or leave both empty." });
    const back: Record<string, string> = { from_3: "12:00", to_3: "11:00" };
    expect(hoursFrom((n) => back[n] ?? "")).toEqual({ error: "Wednesday: the end comes after the start." });
  });

  it("groups free times by the business's day", () => {
    const free = ["2027-03-01T04:30:00Z", "2027-03-01T05:15:00Z", "2027-03-02T04:30:00Z"];
    const days = byDay(free, "Asia/Kolkata");
    expect(days.map((d) => d.times.length)).toEqual([2, 1]);
    expect(clockLabel(free[0]!, "Asia/Kolkata")).toMatch(/^10:00\s?am$/i);
  });

  it("knows the page's tokens and says problems plainly", () => {
    expect(isBookToken("a".repeat(64))).toBe(true);
    expect(isBookToken("a".repeat(63))).toBe(false);
    expect(bookingProblem("time_taken")).toContain("pick another");
  });
});

describe("weekOfCalls", () => {
  it("lays the next 7 days out in the business's zone with each day's calls in time order", async () => {
    const { weekOfCalls } = await import("@/lib/booking");
    const now = new Date("2026-12-28T20:00:00Z"); // 29 Dec 01:30 in Kolkata
    const days = weekOfCalls(
      [
        { id: "b", starts_at: "2026-12-29T09:00:00Z" },
        { id: "a", starts_at: "2026-12-29T04:30:00Z" },
        { id: "c", starts_at: "2027-01-04T05:00:00Z" },
        { id: "late", starts_at: "2027-01-05T05:00:00Z" },
      ],
      "Asia/Kolkata",
      now,
    );
    expect(days).toHaveLength(7);
    expect(days[0]?.key).toBe("2026-12-29");
    expect(days[0]?.calls.map((c) => c.id)).toEqual(["a", "b"]);
    expect(days[6]?.key).toBe("2027-01-04");
    expect(days[6]?.calls.map((c) => c.id)).toEqual(["c"]);
    expect(days.flatMap((d) => d.calls).some((c) => c.id === "late")).toBe(false);
    expect(days[1]?.calls).toEqual([]);
  });
});
