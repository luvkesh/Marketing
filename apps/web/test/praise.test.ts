import { describe, expect, it } from "vitest";

import { MAX_WORDS, monthOf, praiseNumbers, startingWords, type PraiseCandidate, type PraiseQuote } from "@/lib/praise";

describe("Praise Posts", () => {
  it("starts a quote with the review's own words, whole sentences, never past the limit", () => {
    expect(startingWords("  Lovely   stay.\nKind staff! ")).toBe("Lovely stay. Kind staff!");
    const long = "The staff were wonderful and kind to us. ".repeat(10);
    const words = startingWords(long);
    expect(words.length).toBeLessThanOrEqual(MAX_WORDS);
    expect(words.endsWith(".")).toBe(true);
    expect(long.replace(/\s+/g, " ")).toContain(words);
    // One long sentence: cut at a word.
    const run = "word ".repeat(100);
    const cut = startingWords(run);
    expect(cut.length).toBeLessThanOrEqual(MAX_WORDS);
    expect(cut.endsWith("word")).toBe(true);
  });

  it("dates a quote by its month only", () => {
    expect(monthOf("2026-12-28T10:00:00Z")).toBe("Dec 2026");
  });

  it("counts what is on the wall, pictures ready and reviews still to ask", () => {
    const q = (fields: Partial<PraiseQuote>) => ({ status: "allowed", picture_status: "none", ...fields }) as PraiseQuote;
    const numbers = praiseNumbers(
      [q({ picture_status: "ready" }), q({}), q({ status: "withdrawn", picture_status: "ready" })],
      [{} as PraiseCandidate],
      1,
    );
    expect(numbers).toEqual({ onWall: 1, pictures: 1, allowed: 2, toAsk: 1 });
  });
});
