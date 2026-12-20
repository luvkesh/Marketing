import { describe, expect, it } from "vitest";

import { callingCode, countryChoices, countryName, numberLocale } from "@/lib/countries";

describe("countries", () => {
  it("knows the calling code of an offered country and nothing for others", () => {
    expect(callingCode("IN")).toBe("91");
    expect(callingCode("us")).toBe("1");
    expect(callingCode("AE")).toBe("971");
    expect(callingCode("ZZ")).toBeNull();
  });

  it("keeps the current country among the choices", () => {
    expect(countryChoices("IN")).toContain("IN");
    expect(countryChoices("FJ")[0]).toBe("FJ");
  });

  it("names a country in the person's language", () => {
    expect(countryName("IN", "en-IN")).toBe("India");
    expect(countryName("IN", "hi-IN")).toBe("भारत");
  });

  it("groups plain numbers the country's way", () => {
    expect((100000).toLocaleString(numberLocale("IN"))).toBe("1,00,000");
    expect((100000).toLocaleString(numberLocale("US"))).toBe("100,000");
    expect(numberLocale("not a country")).toBe("en-IN");
  });
});
