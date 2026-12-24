import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { CURRENCY_LIST } from "@mos/ui/currencies";
import { describe, expect, it } from "vitest";

import { ambiguousAmount, exponent, formatMinor, toMinor } from "@/lib/money";

const apiExponents = (): Record<string, number> => {
  const src = readFileSync(resolve(__dirname, "../../api/src/mos/core/money.py"), "utf8");
  const block = src.split("_EXPONENTS = {")[1]!.split("}")[0]!;
  return Object.fromEntries([...block.matchAll(/"([A-Z]{3})": (\d)/g)].map((m) => [m[1]!, Number(m[2])]));
};

describe("minor-unit exponents (ISO 4217)", () => {
  it("agree with mos.core.money for every currency a business can pick", () => {
    const api = apiExponents();
    for (const { code } of CURRENCY_LIST) expect(exponent(code), code).toBe(api[code] ?? 2);
  });

  it("know the currencies with no decimals and with three", () => {
    for (const code of ["UGX", "PYG", "XAF", "XOF", "RWF", "KMF", "GNF", "DJF", "VUV", "XPF", "BIF"]) {
      expect(exponent(code), code).toBe(0);
    }
    for (const code of ["TND", "LYD", "IQD"]) expect(exponent(code), code).toBe(3);
    expect(toMinor("1.5", "UGX")).toBeNull();
    expect(toMinor("1500", "UGX")).toBe(1500);
    expect(toMinor("1.234", "TND")).toBe(1234);
    expect(formatMinor(1500, "UGX", "en")).toMatch(/1,500$/);
  });
});

describe("amounts that read two ways", () => {
  it("refuses a point followed by exactly three digits in a currency with fewer decimals", () => {
    expect(toMinor("1.000", "EUR")).toBeNull();
    expect(toMinor("12.500", "USD")).toBeNull();
    expect(toMinor("1.000", "JPY")).toBeNull();
    expect(ambiguousAmount(" 1.000 ", "EUR")).toBe(true);
  });

  it("keeps every clear form working", () => {
    expect(toMinor("1.000", "KWD")).toBe(1000);
    expect(toMinor("0.500", "EUR")).toBe(50);
    expect(toMinor("1000", "EUR")).toBe(100000);
    expect(toMinor("1,000", "EUR")).toBe(100000);
    expect(toMinor("1,000.50", "EUR")).toBe(100050);
    expect(toMinor("1234.56", "EUR")).toBe(123456);
    expect(toMinor("1.0000", "EUR")).toBe(100);
    expect(ambiguousAmount("1.00", "EUR")).toBe(false);
  });
});
