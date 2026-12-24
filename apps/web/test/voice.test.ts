import { describe, expect, it } from "vitest";

import { SOURCE_ONE, parseTerms, periodDays, sourcesLine } from "@/lib/voice";

describe("what customers say", () => {
  it("reads terms from a list", () => {
    expect(parseTerms("Slow, booking  failed\nslow,, ")).toEqual(["slow", "booking failed"]);
    expect(parseTerms(" ")).toEqual([]);
  });

  it("keeps only the periods it offers", () => {
    expect(periodDays("7")).toBe(7);
    expect(periodDays(["90"])).toBe(90);
    expect(periodDays("12")).toBe(30);
    expect(periodDays(undefined)).toBe(30);
  });

  it("says where messages came from, largest first", () => {
    expect(sourcesLine({ comment: 1, review: 3, whatsapp: 0 })).toBe("3 reviews, 1 comment");
    expect(sourcesLine({ whatsapp: 1, comment: 17 })).toBe("17 comments, 1 WhatsApp message");
    expect(sourcesLine({})).toBe("");
  });

  it("names one message's source in the singular", () => {
    expect(SOURCE_ONE.review).toBe("Review");
    expect(SOURCE_ONE.comment).toBe("Comment");
  });
});
