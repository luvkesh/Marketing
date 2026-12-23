import { describe, expect, it } from "vitest";

import { hasPassed, isOverdue, nowIn, pastNote } from "@/lib/calendar-past";

// 18:00 in Kolkata on 22 Dec 2026.
const at = new Date("2026-12-22T12:30:00Z");

describe("past times on the brand's clock", () => {
  it("reads the time now in the brand's zone", () => {
    expect(nowIn("Asia/Kolkata", at)).toBe("2026-12-22T18:00:00");
    expect(nowIn("Not/A_Zone", at)).toBe("2026-12-22T12:30:00");
  });

  it("says when a planned time has passed", () => {
    const now = nowIn("Asia/Kolkata", at);
    expect(hasPassed("2026-12-22T08:00:00", now)).toBe(true);
    expect(hasPassed("2026-12-22T18:30:00", now)).toBe(false);
    expect(isOverdue({ status: "planned", planned_local: "2026-11-02T09:00:00" }, now)).toBe(true);
    // An idea or a post being made is not "missed".
    expect(isOverdue({ status: "idea", planned_local: "2026-11-02T09:00:00" }, now)).toBe(false);
    expect(isOverdue({ status: "planned", planned_local: "2027-01-02T09:00:00" }, now)).toBe(false);
    // An entry whose post was scheduled or went out is not missed either (bug t5-2).
    const posted = { label: "Posted", tone: "success" };
    expect(isOverdue({ status: "planned", planned_local: "2026-11-02T09:00:00" }, now, posted)).toBe(false);
  });

  it("warns in the message, and only for a past time", () => {
    const e = (planned_local: string, status = "planned") => ({ planned_local, status, timezone: "Asia/Kolkata" });
    expect(pastNote(e("2026-12-22T08:00:00"), at)).toMatch(/already passed/);
    expect(pastNote(e("2026-12-23T08:00:00"), at)).toBe("");
    expect(pastNote(e("2026-12-22T08:00:00", "cancelled"), at)).toBe("");
  });
});
