import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const css = readFileSync(fileURLToPath(new URL("../app/landing.css", import.meta.url)), "utf8");

/** The landing tokens set inside the first block that starts at `selector`. */
function tokens(selector: string): string[] {
  const start = css.indexOf(selector);
  expect(start, selector).toBeGreaterThan(-1);
  const body = css.slice(start, css.indexOf("}", start));
  return [...body.matchAll(/(--sg-[\w-]+):\s*([^;]+);/g)].map((m) => `${m[1]}=${m[2]}`);
}

function value(list: string[], name: string): string {
  const found = list.find((t) => t.startsWith(`${name}=`));
  expect(found, name).toBeDefined();
  return (found ?? "").slice(name.length + 1);
}

/** WCAG relative luminance of a #rrggbb colour. */
function luminance(hex: string): number {
  const channel = (i: number) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

describe("landing page theme", () => {
  const light = tokens(".sg {");
  const chosen = tokens(':root[data-theme="dark"] .sg');
  const device = tokens(':root:not([data-theme="light"]) .sg');

  it("uses the same dark colours when chosen and when the device is dark", () => {
    expect(chosen.length).toBeGreaterThan(15);
    expect(device).toEqual(chosen);
  });

  it("gives every dark colour a light one", () => {
    const lightNames = light.map((t) => t.split("=")[0]);
    for (const token of chosen) expect(lightNames).toContain(token.split("=")[0]);
  });

  it("does not pin the page to light", () => {
    expect(css).not.toMatch(/color-scheme:\s*light\s*;/);
  });

  it.each([
    ["light", light],
    ["dark", chosen],
  ])("keeps text readable in %s mode", (_, list) => {
    for (const background of ["--sg-bg", "--sg-soft", "--sg-surface"]) {
      for (const text of ["--sg-fg", "--sg-muted", "--sg-dim"]) {
        expect(contrast(value(list, text), value(list, background)), `${text} on ${background}`).toBeGreaterThanOrEqual(4.5);
      }
    }
    expect(contrast(value(list, "--sg-on-fg"), value(list, "--sg-fg"))).toBeGreaterThanOrEqual(4.5);
  });
});
