import { describe, expect, it } from "vitest";

import { leadBand, pointsText, syncStatus } from "@/lib/leads";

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

describe("CRM syncs", () => {
  it("says where a sync stands in plain words", () => {
    expect(syncStatus("partial")).toEqual({ label: "Partly sent", tone: "warning" });
    expect(syncStatus("done").label).toBe("Sent");
  });
});
