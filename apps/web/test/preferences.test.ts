import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { HI_GROUPS, HI_PAGES, localizeNav } from "@/lib/i18n/nav";
import { NAV, NAV_GROUPS } from "@/lib/nav";
import {
  asTheme,
  chosenLocale,
  CURRENCIES,
  currencyChoices,
  currencyName,
  themeAttribute,
  themeColors,
} from "@/lib/preferences";

const styles = readFileSync(fileURLToPath(new URL("../../../packages/ui/src/styles.css", import.meta.url)), "utf8");

/** The custom properties set inside the first block that starts at `selector`. */
function tokens(selector: string): string[] {
  const start = styles.indexOf(selector);
  expect(start, selector).toBeGreaterThan(-1);
  const body = styles.slice(start, styles.indexOf("}", start));
  return [...body.matchAll(/(--mos-[\w-]+):\s*([^;]+);/g)].map((m) => `${m[1]}=${m[2]}`);
}

describe("theme", () => {
  it("reads light, dark or auto, and treats anything else as auto", () => {
    expect(asTheme("dark")).toBe("dark");
    expect(asTheme("light")).toBe("light");
    expect(asTheme("")).toBe("auto");
    expect(asTheme("purple")).toBe("auto");
    expect(asTheme(undefined)).toBe("auto");
  });

  it("marks <html> only for a fixed choice, so auto follows the device", () => {
    expect(themeAttribute("auto")).toBeUndefined();
    expect(themeAttribute("dark")).toBe("dark");
    expect(themeAttribute("light")).toBe("light");
  });

  it("colours the browser bar for the chosen theme, and by device only for auto", () => {
    expect(themeColors("auto").map((t) => t.color)).toEqual(["#ffffff", "#0d0e12"]);
    expect(themeColors("dark").map((t) => t.color)).toEqual(["#0d0e12", "#0d0e12"]);
    expect(themeColors("light").map((t) => t.color)).toEqual(["#ffffff", "#ffffff"]);
    expect(themeColors("dark").map((t) => t.media)).toEqual(themeColors("auto").map((t) => t.media));
  });

  it("uses the same dark tokens when chosen and when the device is dark", () => {
    const chosen = tokens(':root[data-theme="dark"]');
    const device = tokens(':root:not([data-theme="light"])');
    expect(chosen.length).toBeGreaterThan(15);
    expect(device).toEqual(chosen);
    // Every light token has a dark one.
    const names = (list: string[]) => list.map((t) => t.split("=")[0]).sort();
    expect(names(chosen)).toEqual(names(tokens(":root {")));
  });
});

describe("language", () => {
  it("is English (India) unless the person chose Hindi", () => {
    expect(chosenLocale(undefined)).toBe("en-IN");
    expect(chosenLocale("fr-FR")).toBe("en-IN");
    expect(chosenLocale("hi-IN")).toBe("hi-IN");
  });

  it("names every page and group of the menu in Hindi, each once", () => {
    for (const item of NAV) expect(HI_PAGES[item.segment], item.segment).toBeTruthy();
    for (const group of NAV_GROUPS) expect(HI_GROUPS[group.id], group.id).toBeTruthy();
    expect(Object.keys(HI_PAGES).sort()).toEqual(NAV.map((i) => i.segment).sort());
    const labels = Object.values(HI_PAGES);
    expect(new Set(labels).size).toBe(labels.length);
  });

  it("keeps the English name searchable when the menu is in Hindi", () => {
    const { items, groups } = localizeNav(NAV, NAV_GROUPS, "hi-IN");
    const budgets = items.find((i) => i.segment === "budgets")!;
    expect(budgets.label).toBe("बजट");
    expect(budgets.aliases).toContain("Budgets");
    expect(budgets.aliases).toContain("spend limits");
    expect(groups.find((g) => g.id === "settings")!.label).toBe("सेटिंग्स");
    expect(localizeNav(NAV, NAV_GROUPS, "en-IN").items).toEqual([...NAV]);
  });
});

describe("currency", () => {
  it("offers common currencies and keeps one saved earlier", () => {
    expect(CURRENCIES[0]).toBe("INR");
    expect(currencyChoices("USD")).toEqual([...CURRENCIES]);
    expect(currencyChoices("CHF")).toEqual(["CHF", ...CURRENCIES]);
  });

  it("names a currency in the person's language", () => {
    expect(currencyName("INR", "en-IN")).toBe("Indian Rupee (INR)");
    expect(currencyName("INR", "hi-IN")).toMatch(/\(INR\)$/);
    expect(currencyName("XYZ", "en-IN")).toBe("XYZ");
  });
});
