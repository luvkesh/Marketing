import { describe, expect, it } from "vitest";

import { behindLabel, datesText, kindLabel } from "@/lib/festivals";

describe("festivals", () => {
  it("names kinds and where planning stands in plain words", () => {
    expect(kindLabel("travel_season")).toBe("Travel season");
    expect(behindLabel("publish", 0).tone).toBe("danger");
    expect(behindLabel("publish", 2).label).toBe("2 posts planned");
    expect(behindLabel(null, 0).label).toBe("Not yet");
  });

  it("writes one day or a range", () => {
    expect(datesText("2027-10-29", "2027-10-29")).toBe("29 Oct 2027");
    expect(datesText("2027-10-01", "2027-11-15")).toBe("1 Oct 2027 to 15 Nov 2027");
  });
});
