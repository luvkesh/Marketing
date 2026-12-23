import { describe, expect, it } from "vitest";

import { behindLabel, datesText, eventProblem, kindLabel } from "@/lib/festivals";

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
