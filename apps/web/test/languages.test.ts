import { describe, expect, it } from "vitest";

import {
  andList,
  glossaryOf,
  glossaryText,
  isRtl,
  languageLabel,
  languageNamesOf,
  languagesFromSetup,
  languagesNotWritten,
  marketName,
  notWrittenNotice,
} from "@/lib/languages";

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

describe("setup's languages are Languages and markets' list (V1-N2)", () => {
  it("makes the setting what was picked, removing as well as adding", () => {
    expect(languagesFromSetup(["English"], "en-IN")).toEqual({ languages: ["en-IN"], main_language: "en-IN" });
    expect(languagesFromSetup(["English", "Hindi"], "en-IN")?.languages).toEqual(["en-IN", "hi-IN"]);
  });
  it("keeps the main language while it is picked, else English, else the first", () => {
    expect(languagesFromSetup(["English", "Hindi"], "hi-IN")?.main_language).toBe("hi-IN");
    expect(languagesFromSetup(["Tamil", "English"], "hi-IN")?.main_language).toBe("en-IN");
    expect(languagesFromSetup(["Tamil", "Hindi"], "en-IN")?.main_language).toBe("ta-IN");
    expect(languagesFromSetup(["Tamil"], null)?.main_language).toBe("ta-IN");
  });
  it("leaves the setting alone when nothing the app writes in was picked", () => {
    expect(languagesFromSetup([], "en-IN")).toBeNull();
    expect(languagesFromSetup(["French"], "en-IN")).toBeNull();
  });
  it("names the languages it could not add", () => {
    expect(languagesNotWritten(["English", "French", "french", " Klingon "])).toEqual(["French", "Klingon"]);
    expect(languageNamesOf(["hindi", "French", "English"])).toEqual(["Hindi", "English"]);
    expect(notWrittenNotice("French")).toBe(
      "Your AI team can't write in French yet, so it was not added to your languages. The rest of your answers were saved.",
    );
    expect(notWrittenNotice("French,Klingon")).toContain("French and Klingon yet, so they were");
    expect(notWrittenNotice("Hindi")).toBeNull();
    expect(notWrittenNotice(undefined)).toBeNull();
    expect(andList(["A", "B", "C"])).toBe("A, B and C");
  });
});
