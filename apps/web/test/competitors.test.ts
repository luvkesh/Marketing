import { describe, expect, it } from "vitest";

import { changeSummary, countsLine, domainOf, readingProblem, watchHint } from "@/lib/competitors";

describe("watching a competitor's page", () => {
  it("names only the chosen competitor's sites (R1-08)", () => {
    expect(watchHint(["goibibo.com"])).toBe("A page on goibibo.com.");
    expect(watchHint(["a.com", "b.com", "a.com"])).toBe("A page on a.com, b.com.");
    expect(watchHint(["a.com", "b.com", "c.com", "d.com"])).toBe("A page on a.com, b.com, c.com or another of their 4 sites.");
    expect(watchHint([])).toBeNull();
  });
});

describe("competitor words (t3 round three)", () => {
  it("takes a website pasted in capitals (t3-9)", () => {
    expect(domainOf("HTTPS://RajYatra.in")).toBe("rajyatra.in");
    expect(domainOf(" Http://www.Example.com/path?x=1 ")).toBe("www.example.com");
    expect(domainOf("example.com")).toBe("example.com");
  });

  it("says why a reading did not work, without codes (t3-2)", () => {
    expect(readingProblem("unknown_host")).toBe("There is no site with that name.");
    expect(readingProblem("robots_txt")).toContain("robots.txt");
    expect(readingProblem("not_returned: Instagram returned nothing (private or age-gated)")).toBe(
      "Instagram returned nothing. The account may be private or age-restricted.",
    );
    expect(readingProblem(null)).toBe("The page could not be captured.");
  });

  it("names Instagram counts in words (t3-7)", () => {
    expect(countsLine({ media_count: 309, followers_count: 87225 })).toBe("87,225 followers · 309 posts");
    expect(countsLine({ media_count: 1 })).toBe("1 post");
    expect(countsLine({})).toBe("");
  });

  it("shows money as the app does and counts lines right (t3-5, t3-8)", () => {
    const price = (kind: string, detail: Record<string, unknown>) => changeSummary({ kind, summary: "stored", detail });
    expect(price("price_up", { before: 792_800, after: 817_800, currency: "INR", context: "flights from Delhi to Goa from" })).toBe(
      "Price up: flights from Delhi to Goa from ₹7,928.00 → ₹8,178.00",
    );
    expect(price("price_new", { after: 12_500_000, currency: "INR", context: "Tour" })).toBe("New price: Tour ₹1,25,000.00");
    expect(price("price_gone", { before: 100, currency: "INR" })).toBe("stored"); // found before the words were kept
    expect(price("text_changed", { added_count: 1, gone_count: 0 })).toBe("Page changed: 1 new line");
    expect(price("text_changed", { added_count: 2, gone_count: 3 })).toBe("Page changed: 2 new lines, 3 gone");
    expect(price("new_posts", { new: 3 })).toBe("stored");
  });
});
