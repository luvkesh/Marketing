import { describe, expect, it } from "vitest";

import { glossaryOf, glossaryText, isRtl, languageLabel, marketName } from "@/lib/languages";

describe("languages", () => {
  it("names languages in English and in their own script", () => {
    expect(languageLabel("ta-IN")).toBe("Tamil (தமிழ்)");
    expect(languageLabel("en-IN")).toBe("English");
    expect(languageLabel("xx")).toBe("xx");
    expect(isRtl("ur-IN")).toBe(true);
    expect(isRtl("hi-IN")).toBe(false);
  });

  it("reads the glossary one word per line with an optional note", () => {
    const terms = glossaryOf("Skyways - our name\n\nSkyways\nGoa Getaway – a product");
    expect(terms).toEqual([
      { term: "Skyways", note: "our name" },
      { term: "Goa Getaway", note: "a product" },
    ]);
    expect(glossaryText(terms)).toBe("Skyways - our name\nGoa Getaway - a product");
  });

  it("names a market by its region and country", () => {
    const name = (c: string) => ({ IN: "India", AE: "United Arab Emirates" })[c] ?? c;
    expect(marketName({ country: "IN", region: "Tamil Nadu" }, name)).toBe("Tamil Nadu, India");
    expect(marketName({ country: "AE", region: "" }, name)).toBe("United Arab Emirates");
  });
});
