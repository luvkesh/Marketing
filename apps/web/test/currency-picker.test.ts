import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { CURRENCY_LIST, currencyInfo, currencyLabel, POPULAR_CURRENCIES, searchCurrencies } from "@mos/ui/currencies";
import { describe, expect, it } from "vitest";

const codes = (q: string) => searchCurrencies(q).map((c) => c.code);

describe("currency list", () => {
  it("offers exactly the currencies the API accepts (mos.core.money.KNOWN_CURRENCIES)", () => {
    const src = readFileSync(resolve(__dirname, "../../api/src/mos/core/money.py"), "utf8");
    const block = src.split("KNOWN_CURRENCIES")[1]!.split(")")[0]!;
    const api = [...block.matchAll(/"([A-Z]{3})"/g)].map((m) => m[1]).sort();
    expect(CURRENCY_LIST.map((c) => c.code).sort()).toEqual(api);
  });

  it("has a name for every currency and its popular ones in the list", () => {
    for (const c of CURRENCY_LIST) expect(c.name.length, c.code).toBeGreaterThan(2);
    for (const c of POPULAR_CURRENCIES) expect(CURRENCY_LIST.some((x) => x.code === c), c).toBe(true);
  });

  it("shows the sign, the code and the name", () => {
    expect(currencyLabel("INR")).toBe("₹ INR · Indian Rupee");
    expect(currencyLabel("usd")).toBe("$ USD · US Dollar");
    expect(currencyLabel("AED")).toBe("د.إ AED · United Arab Emirates Dirham");
    expect(currencyLabel("ALL")).toBe("ALL · Albanian Lek");
    expect(currencyInfo("XYZ")).toEqual({ code: "XYZ", name: "XYZ", symbol: "" });
  });
});

describe("searching currencies", () => {
  it("puts the ones used most first when nothing is typed", () => {
    expect(codes("").slice(0, POPULAR_CURRENCIES.length)).toEqual([...POPULAR_CURRENCIES]);
    expect(codes("")).toHaveLength(CURRENCY_LIST.length);
  });

  it("finds a currency by its code, sign or name, in any case", () => {
    expect(codes("inr")[0]).toBe("INR");
    expect(codes("₹")[0]).toBe("INR");
    expect(codes("€")[0]).toBe("EUR");
    expect(codes("£")[0]).toBe("GBP");
    expect(codes("rupee")[0]).toBe("INR");
    expect(codes("dirham")[0]).toBe("AED");
    expect(codes("Swiss")).toEqual(["CHF"]);
  });

  it("knows the country and everyday words", () => {
    expect(codes("dubai")).toEqual(["AED"]);
    expect(codes("sterling")).toEqual(["GBP"]);
    expect(codes("saudi")[0]).toBe("SAR");
  });

  it("lists every dollar for $, the US dollar first", () => {
    const dollars = codes("$");
    expect(dollars.slice(0, 4)).toEqual(["USD", "SGD", "AUD", "CAD"]);
    expect(dollars).toEqual(expect.arrayContaining(["SGD", "AUD", "CAD", "HKD"]));
  });

  it("ignores accents and finds nothing for nonsense", () => {
    expect(codes("krona")).toEqual(expect.arrayContaining(["SEK", "ISK"]));
    expect(codes("zzzz")).toEqual([]);
  });
});
