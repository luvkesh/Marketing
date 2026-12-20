import { describe, expect, it } from "vitest";

import { adGaps, defaultObjective, linkHost, madeHere, objectiveName, objectiveOrder, suggestedKpi } from "@/lib/ads";

const META = {
  objectives: ["OUTCOME_APP_PROMOTION", "OUTCOME_AWARENESS", "OUTCOME_SALES", "OUTCOME_TRAFFIC"],
  ad_objectives: ["OUTCOME_AWARENESS", "OUTCOME_TRAFFIC"],
  ad_group_objectives: ["OUTCOME_AWARENESS", "OUTCOME_TRAFFIC"],
};
const GOOGLE = { objectives: ["SEARCH", "DISPLAY"], ad_objectives: [], ad_group_objectives: ["SEARCH"] };

describe("ad setup lists", () => {
  it("starts on the first aim that makes an ad here, else the platform's first", () => {
    expect(defaultObjective(META)).toBe("OUTCOME_TRAFFIC");
    expect(defaultObjective({ objectives: ["OUTCOME_AWARENESS", "OUTCOME_SALES"], ad_objectives: ["OUTCOME_AWARENESS"] })).toBe(
      "OUTCOME_AWARENESS",
    );
    expect(defaultObjective(GOOGLE)).toBe("SEARCH");
    expect(defaultObjective({ objectives: [], ad_objectives: [] })).toBe("");
  });

  it("offers aims in a fixed order, unknown ones last", () => {
    expect(objectiveOrder(["OUTCOME_SALES", "OUTCOME_NEW", "OUTCOME_TRAFFIC"])).toEqual(["OUTCOME_TRAFFIC", "OUTCOME_SALES", "OUTCOME_NEW"]);
  });

  it("names aims in plain words and falls back to the platform's term", () => {
    expect(objectiveName("OUTCOME_TRAFFIC")).toBe("Visits to your website");
    expect(objectiveName("SEARCH")).toBe("Show up in Google searches");
    expect(objectiveName("OUTCOME_NEW")).toBe("OUTCOME_NEW");
  });

  it("says what is made here for each aim", () => {
    expect(madeHere(META, "OUTCOME_TRAFFIC")).toMatch(/and its ad from your approved post/);
    expect(madeHere(GOOGLE, "SEARCH")).toMatch(/you write its ads on the platform/);
    expect(madeHere(META, "OUTCOME_SALES")).toMatch(/campaign only/);
  });

  it("suggests a judging number the campaign's own numbers give", () => {
    const kpis = ["cpc", "cpm", "ctr", "impressions"];
    expect(suggestedKpi("OUTCOME_AWARENESS", kpis)).toBe("cpm");
    expect(suggestedKpi("OUTCOME_TRAFFIC", kpis)).toBe("cpc");
    expect(suggestedKpi("OUTCOME_SALES", kpis)).toBe("cpc");
    expect(suggestedKpi("OUTCOME_AWARENESS", ["ctr"])).toBe("ctr");
    expect(suggestedKpi("OUTCOME_AWARENESS", [])).toBe("cpc");
  });
});

describe("ad preview", () => {
  it("shows the host of an https link only", () => {
    expect(linkHost(" https://www.example.com/hills?x=1 ")).toBe("www.example.com");
    expect(linkHost("http://example.com")).toBeNull();
    expect(linkHost("https://localhost")).toBeNull();
    expect(linkHost("example.com")).toBeNull();
    expect(linkHost("")).toBeNull();
  });

  it("lists what keeps the ad from being made", () => {
    expect(adGaps(undefined, "")).toEqual(["Choose the post the ad is made from."]);
    expect(adGaps({ text: " ", images: [] }, "http://x.com")).toEqual([
      "The post has no text for the ad: add it in the Studio.",
      "The post has no picture: an ad here shows one.",
      "Add where the ad links to: an https:// address.",
    ]);
    expect(adGaps({ text: "Hills", images: ["/a"] }, "https://example.com")).toEqual([]);
  });
});
