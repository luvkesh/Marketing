import { describe, expect, it, vi } from "vitest";

import { callingCode, countryChoices, countryName, currencyOf, guessCountry, numberLocale, zoneFor } from "@/lib/countries";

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

  it("gives every offered country a fixed English name, the same on the server and in a browser (t1-5)", () => {
    expect(countryName("HK", "en-IN")).toBe("Hong Kong");
    expect(countryName("hk", "en-IN")).toBe("Hong Kong");
    // A country outside the list still gets the runtime's name.
    expect(countryName("FJ", "en-IN")).toBe("Fiji");
    // With the runtime's names gone, every offered country still has its name.
    const spy = vi.spyOn(Intl, "DisplayNames").mockImplementation(() => {
      throw new Error("no ICU names here");
    });
    try {
      for (const c of countryChoices("IN")) expect(countryName(c, "en-IN"), c).not.toBe(c);
      expect(countryName("FJ", "en-IN")).toBe("FJ");
    } finally {
      spy.mockRestore();
    }
  });

  it("groups plain numbers the country's way", () => {
    expect((100000).toLocaleString(numberLocale("IN"))).toBe("1,00,000");
    expect((100000).toLocaleString(numberLocale("US"))).toBe("100,000");
    expect(numberLocale("not a country")).toBe("en-IN");
  });
});

describe("currencyOf", () => {
  it("gives every offered country its own currency, so a new market need not be priced in rupees", () => {
    expect(currencyOf("AE")).toBe("AED");
    expect(currencyOf("in")).toBe("INR");
    expect(currencyOf("ZZ")).toBeNull();
    for (const c of countryChoices("IN")) expect(currencyOf(c)).toMatch(/^[A-Z]{3}$/);
  });
});

describe("where a new business starts", () => {
  it("guesses the country from the browser's time zone, then its language, then India", () => {
    expect(guessCountry("Europe/London", ["en-US"])).toBe("GB");
    expect(guessCountry("Asia/Calcutta", [])).toBe("IN");
    expect(guessCountry("America/Chicago", [])).toBe("US");
    expect(guessCountry("UTC", ["en-AU", "en"])).toBe("AU");
    expect(guessCountry("UTC", ["zh-Hant-HK"])).toBe("HK");
    expect(guessCountry("Antarctica/Troll", ["fr"])).toBe("IN");
    expect(guessCountry(null)).toBe("IN");
  });

  it("keeps the browser's zone only when it is one of the country's", () => {
    expect(zoneFor("US", "America/Los_Angeles")).toBe("America/Los_Angeles");
    expect(zoneFor("US", "Europe/London")).toBe("America/New_York");
    expect(zoneFor("GB", "Asia/Kolkata")).toBe("Europe/London");
    expect(zoneFor("IN", "Asia/Calcutta")).toBe("Asia/Kolkata");
    expect(zoneFor("IN", "")).toBe("Asia/Kolkata");
    expect(zoneFor("XX", "Europe/Paris")).toBe("UTC");
  });

  it("knows a main zone and a currency for every country offered", () => {
    for (const code of countryChoices("IN")) {
      const zone = zoneFor(code);
      expect(zone, code).not.toBe("UTC");
      expect(() => new Intl.DateTimeFormat("en", { timeZone: zone })).not.toThrow();
      expect(currencyOf(code), code).toMatch(/^[A-Z]{3}$/);
    }
  });
});
