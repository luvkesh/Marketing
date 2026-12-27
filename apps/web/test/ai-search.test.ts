import { describe, expect, it } from "vitest";

import { counts, countryName, heard, outsideLink, topSources, type Tally } from "@/lib/ai-search";

const ok = (value: number) => ({ status: "ok", value: String(value) });
const none = { status: "unavailable", value: null, reason: "no answer" };
const tally = (named: number | null, answered: number | null, asked = 2): Tally => ({
  provider: "chatgpt",
  asked,
  named: named === null ? none : ok(named),
  answered: answered === null ? none : ok(answered),
  cited: named === null ? none : ok(0),
});

describe("AI search page words", () => {
  it("says counts are of sampled answers", () => {
    expect(heard(tally(1, 2))).toBe("Named you in 1 of 2 sampled answers");
    expect(heard(tally(1, 1))).toBe("Named you in 1 of 1 sampled answer");
  });

  it("never shows a missing answer as zero", () => {
    expect(heard(tally(null, null))).toBe("No answers yet");
    expect(heard(tally(null, null, 0))).toBe("Not asked");
    expect(counts(tally(null, null))).toBeNull();
    expect(counts(tally(0, 2))).toEqual({ named: 0, answered: 2, cited: 0 });
    // Bug t2-8: no website on record, so "cited" is unknown, not 0.
    expect(counts({ ...tally(1, 2), cited: none })).toEqual({ named: 1, answered: 2, cited: null });
  });

  it("links only to web addresses", () => {
    expect(outsideLink("https://example.com/a")).toBe(true);
    expect(outsideLink("javascript:alert(1)")).toBe(false);
    expect(outsideLink("not a url")).toBe(false);
  });

  it("counts a site once per answer, most used first", () => {
    const answers = [
      { sources: [{ domain: "a.example", own: false }, { domain: "a.example", own: false }, { domain: "me.example", own: true }] },
      { sources: [{ domain: "a.example", own: false }] },
    ];
    expect(topSources(answers)).toEqual([
      { domain: "a.example", own: false, answers: 2 },
      { domain: "me.example", own: true, answers: 1 },
    ]);
  });
});

describe("the country asked for", () => {
  it("is named, not a two-letter code", () => {
    expect(countryName("IN")).toBe("India");
    expect(countryName("in")).toBe("India");
    expect(countryName("India")).toBe("India");
  });

  it("keeps a code no one assigned instead of saying Unknown Region", () => {
    expect(countryName("ZZ")).toBe("ZZ");
  });
});
