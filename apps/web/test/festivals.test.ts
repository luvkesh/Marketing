import { describe, expect, it } from "vitest";

import { behindLabel, datesText, EVENT_LABELS, eventProblem, firstPostSlot, kindLabel } from "@/lib/festivals";
import { problemState } from "@/lib/form";

describe("festivals", () => {
  it("names kinds and where planning stands in plain words", () => {
    expect(kindLabel("travel_season")).toBe("Travel season");
    expect(behindLabel("publish", 0).tone).toBe("danger");
    expect(behindLabel("publish", 2).label).toBe("2 posts on the calendar for it");
    // A post added as an idea counts too, so the words do not say "planned" (R1-11).
    expect(behindLabel(null, 1).label).toBe("1 post on the calendar for it");
    expect(behindLabel(null, 0).label).toBe("Not yet");
  });

  it("writes one day or a range", () => {
    expect(datesText("2027-10-29", "2027-10-29")).toBe("29 Oct 2027");
    expect(datesText("2027-10-01", "2027-11-15")).toBe("1 Oct 2027 to 15 Nov 2027");
  });
});

describe("eventProblem (bug sweep)", () => {
  it("says plainly when the name is blank or a place code is not one", () => {
    expect(eventProblem({ name: "   ", regions: [] })).toBe("Give the date a name.");
    expect(eventProblem({ name: "Onam", regions: ["India", "IN-KL"] })).toBe(
      "“India” is not a place code. Use 2-letter country codes, or a country and state, for example IN or IN-KL.",
    );
    expect(eventProblem({ name: "Onam", regions: ["in", "IN-KL"] })).toBeNull();
  });
});

describe("firstPostSlot (bug t2-7)", () => {
  const zone = "Asia/Kolkata";
  it("keeps the first-post day at 10:00 while it is ahead", () => {
    expect(firstPostSlot("2026-12-30", zone, new Date("2026-12-24T13:35:00Z"))).toEqual({ date: "2026-12-30", time: "10:00" });
  });
  it("starts a late post at the next whole hour today, never a time already past", () => {
    // 19:05 IST on 24 Dec.
    expect(firstPostSlot("2026-12-18", zone, new Date("2026-12-24T13:35:00Z"))).toEqual({ date: "2026-12-24", time: "20:00" });
    // 07:10 IST: 10:00 is still ahead.
    expect(firstPostSlot("2026-12-24", zone, new Date("2026-12-24T01:40:00Z"))).toEqual({ date: "2026-12-24", time: "10:00" });
  });
  it("moves to tomorrow at 10:00 once today is over", () => {
    // 23:20 IST on 24 Dec.
    expect(firstPostSlot("2026-12-20", zone, new Date("2026-12-24T17:50:00Z"))).toEqual({ date: "2026-12-25", time: "10:00" });
  });
});

describe("a refused date names the form's fields (bug t2-15)", () => {
  it("says First day, not Starts on", () => {
    const error = {
      type: "about:blank",
      status: 422,
      code: "validation_failed",
      title: "request validation failed",
      detail: [{ loc: ["body", "starts_on"], msg: "Value error, must be within 10 years of today", type: "value_error" }],
    };
    const state = problemState(error, undefined, EVENT_LABELS);
    expect(state.details?.join(" ")).toContain("First day");
    expect(state.details?.join(" ")).not.toContain("Starts on");
  });
});
