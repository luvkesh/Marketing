import { RuleTester } from "eslint";
import { describe, expect, it } from "vitest";

import i18n from "../eslint-rules/no-literal-text.mjs";
import { en } from "@/lib/i18n/en";
import { hi } from "@/lib/i18n/hi";
import { asLocale, fill, formatDay, formatMoney, formatNumber, negotiate, translator } from "@/lib/i18n";

describe("message catalogues", () => {
  it("has every English key in Hindi, with the same placeholders", () => {
    expect(Object.keys(hi).sort()).toEqual(Object.keys(en).sort());
    const slots = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const key of Object.keys(en) as (keyof typeof en)[]) {
      expect(slots(hi[key]), key).toEqual(slots(en[key]));
    }
  });

  it("fills values and leaves a missing one visible", () => {
    expect(translator("en-IN")("unsubscribe.ask.title", { from: "Aertrip" })).toBe("Unsubscribe from Aertrip");
    expect(translator("hi-IN")("unsubscribe.ask.title", { from: "Aertrip" })).toBe("Aertrip की सदस्यता छोड़ें");
    expect(fill("Hi {name} {other}", { name: "A" })).toBe("Hi A {other}");
  });
});

describe("choosing a language", () => {
  it("follows Accept-Language weights and falls back to English (India)", () => {
    expect(negotiate("hi-IN,hi;q=0.9,en;q=0.8")).toBe("hi-IN");
    expect(negotiate("fr-FR,en;q=0.5,hi;q=0.7")).toBe("hi-IN");
    expect(negotiate("en-GB,en;q=0.9")).toBe("en-IN");
    expect(negotiate("fr,de")).toBe("en-IN");
    expect(negotiate("hi;q=0")).toBe("en-IN");
    expect(negotiate(null)).toBe("en-IN");
    expect(asLocale("xx")).toBeNull();
  });
});

describe("formatting", () => {
  it("groups numbers and INR the Indian way in both languages", () => {
    expect(formatNumber(1234567, "en-IN")).toBe("12,34,567");
    expect(formatNumber(1234567, "hi-IN")).toBe("12,34,567");
    expect(formatMoney(12345678, "INR", "en-IN")).toBe("₹1,23,456.78");
    expect(formatMoney(12345678, "INR", "hi-IN")).toBe("₹1,23,456.78");
  });

  it("writes the day in the given time zone", () => {
    const late = new Date("2026-12-17T20:00:00Z");
    expect(formatDay(late, "en-IN", "Asia/Kolkata")).toContain("18");
    expect(formatDay(late, "en-IN", "UTC")).toContain("17");
  });
});

describe("mos-i18n/no-literal-text", () => {
  it("refuses words written in a localized page and allows catalogue text", () => {
    const tester = new RuleTester({
      languageOptions: { parserOptions: { ecmaFeatures: { jsx: true } } },
    });
    tester.run("no-literal-text", i18n.rules["no-literal-text"], {
      valid: [
        { code: "<p>{t('a.b')}</p>" },
        { code: "<Button title={t('x')} />" },
        { code: "<span>· 3 / 4 →</span>" },
        { code: "<div className='flex gap-4' />" },
      ],
      invalid: [
        { code: "<p>Stop email</p>", errors: 1 },
        { code: "<Button title='Save' />", errors: 1 },
        { code: "<Button submitLabel={'Save'} />", errors: 1 },
        { code: "<Card aria-label={`Change ${x}`} />", errors: 1 },
      ],
    });
  });
});
