import { describe, expect, it } from "vitest";

import { leadBand, pointsText } from "@/lib/leads";

describe("leads", () => {
  it("names the band in plain words, and no band as no recent activity", () => {
    expect(leadBand("hot")).toEqual({ label: "Hot", tone: "success" });
    expect(leadBand("cool").label).toBe("Cool");
    expect(leadBand(null).label).toBe("No recent activity");
  });

  it("rounds a fact's points for reading", () => {
    expect(pointsText("20.00")).toBe("20 points");
    expect(pointsText("7.07")).toBe("7.1 points");
    expect(pointsText("1.00")).toBe("1 point");
  });
});
