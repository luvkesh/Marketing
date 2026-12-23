import { describe, expect, it } from "vitest";

import { dateOnly, dateTime, dateTimeIn, todayIn, zoneLabel, zoneName } from "@/lib/when";

const MOMENT = "2026-12-19T20:30:00Z";

describe("moments in the brand's time zone", () => {
  it("shows the same moment on each brand's own clock", () => {
    expect(dateTime(MOMENT, "Asia/Kolkata")).toBe("20 Dec 2026, 2:00 am");
    expect(dateTime(MOMENT, "Europe/London")).toBe("19 Dec 2026, 8:30 pm");
  });
  it("puts a late evening on the right day", () => {
    expect(dateOnly(MOMENT, "Asia/Kolkata")).toBe("20 Dec 2026");
    expect(dateOnly(MOMENT, "America/New_York")).toBe("19 Dec 2026");
  });
  it("gives today's date in the zone", () => {
    const now = new Date(MOMENT);
    expect(todayIn("Asia/Kolkata", now)).toBe("2026-12-20");
    expect(todayIn("UTC", now)).toBe("2026-12-19");
  });
  it("falls back to UTC for a zone it does not know", () => {
    expect(dateTime(MOMENT, "Not/AZone")).toBe("19 Dec 2026, 8:30 pm");
    expect(todayIn("Not/AZone", new Date(MOMENT))).toBe("2026-12-19");
  });
});

describe("zoneName (bug sweep)", () => {
  it("names a zone by its city, in plain words", () => {
    expect(zoneName("Asia/Kolkata")).toBe("Kolkata time");
    expect(zoneName("America/New_York")).toBe("New York time");
    expect(zoneName("UTC")).toBe("UTC");
    expect(dateTimeIn("2026-12-20T06:15:00Z", "Asia/Kolkata")).toMatch(/\(Kolkata time\)$/);
  });
});

describe("zoneLabel", () => {
  const winter = new Date("2026-12-22T10:00:00Z");
  it("names a zone as people say it, never its raw id", () => {
    expect(zoneLabel("Asia/Kolkata", winter)).toBe("India time (IST)");
    expect(zoneLabel("Asia/Dubai", winter)).toBe("Gulf time (GST)");
    expect(zoneLabel("America/New_York", winter)).toBe("Eastern time");
    expect(zoneLabel("UTC", winter)).toBe("UTC");
    expect(zoneLabel("", winter)).toBe("UTC");
  });
  it("falls back to the city for a zone Intl does not know", () => {
    expect(zoneLabel("Mars/Olympus_Mons", winter)).toBe("Olympus Mons time");
  });
});
