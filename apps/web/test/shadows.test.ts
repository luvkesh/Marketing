import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

/**
 * Stacked cards and their shadows (owner, 2026-12-22: "shadows are breaking"). Cards, tiles and
 * panels are frosted and drawn one after another, so the next one hides whatever shadow of the
 * one before reaches it. A shadow longer than the gap between them showed as a grey band cut
 * off at the next card's edge. The library's rule: the lift under a card, and every elevation
 * level a stacked surface uses, has faded to nothing 12px from the card (the smallest gap the
 * app stacks cards with). Only --mos-shadow-lg, for what floats above the page, may be long.
 */
const css = readFileSync(fileURLToPath(new URL("../../../packages/ui/src/styles.css", import.meta.url)), "utf8");

interface Layer {
  alpha: number;
  y: number;
  blur: number;
  spread: number;
}

/** The outer layers of a box-shadow value written as `X Y blur [spread] rgb(r g b / a)`. */
function layers(value: string): Layer[] {
  return value
    .split(/,(?![^(]*\))/)
    .map((part) => part.trim())
    .filter((part) => part && !part.startsWith("inset") && !part.startsWith("var("))
    .map((part) => {
      const alpha = Number(/\/\s*([\d.]+)\s*\)/.exec(part)?.[1] ?? 1);
      const lengths = part.replace(/rgb\([^)]*\)/, "").trim().split(/\s+/).map((n) => Number.parseFloat(n));
      return { alpha, y: lengths[1] ?? 0, blur: lengths[2] ?? 0, spread: lengths[3] ?? 0 };
    });
}

/** The standard normal distribution's share below z (Abramowitz and Stegun 7.1.26). */
function below(z: number): number {
  const x = Math.abs(z) / Math.SQRT2;
  const t = 1 / (1 + 0.3275911 * x);
  const erf = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  return 0.5 * (1 + Math.sign(z) * erf);
}

/**
 * How dark the shadow is `distance` px under the box, from 0 to 1. A box-shadow is the box
 * moved by its offset, grown by its spread and blurred with a Gaussian of half the blur radius.
 */
function darkness(value: string, distance: number): number {
  let light = 1;
  for (const l of layers(value)) {
    const edge = l.y + l.spread;
    const here = l.blur === 0 ? (distance < edge ? l.alpha : 0) : l.alpha * (1 - below((distance - edge) / (l.blur / 2)));
    light *= 1 - here;
  }
  return 1 - light;
}

/** A token's value in the light theme (the first place it is set). */
function token(name: string): string {
  const found = new RegExp(`${name}:\\s*([^;]+);`).exec(css);
  if (!found?.[1]) throw new Error(`${name} is not set in styles.css`);
  return found[1];
}

/**
 * A token's value in a dark block: the chosen dark theme or the device's dark mode. The two blocks
 * carry the same values (preferences.test.ts), but both are read so neither can slip.
 */
function darkToken(name: string, block: string): string {
  const at = css.indexOf(`${block} {`);
  if (at < 0) throw new Error(`${block} has no rule in styles.css`);
  const body = css.slice(at, css.indexOf("}", at));
  const found = new RegExp(`${name}:\\s*([^;]+);`).exec(body);
  if (!found?.[1]) throw new Error(`${name} is not set in ${block}`);
  return found[1];
}

/** The declarations of the first rule for a selector. */
function rule(selector: string): string {
  const at = css.indexOf(`${selector} {`);
  if (at < 0) throw new Error(`${selector} has no rule in styles.css`);
  return css.slice(at, css.indexOf("}", at));
}

describe("a card's shadow fades out before the next card", () => {
  it("reads a shadow the way a browser draws it", () => {
    // Half of the colour at the shadow's own edge, almost none two blur-halves further out.
    expect(darkness("0 4px 8px rgb(0 0 0 / 0.5)", 4)).toBeCloseTo(0.25, 2);
    expect(darkness("0 4px 8px rgb(0 0 0 / 0.5)", 12)).toBeLessThan(0.02);
    expect(darkness("inset 0 1px 0 rgb(255 255 255 / 0.9), 0 0 0 2px rgb(0 0 0 / 0.5)", 1)).toBe(0.5);
    // The shadow the owner saw cut off: still plainly there 20px under the card.
    expect(darkness("0 12px 40px -10px rgb(0 0 0 / 0.18)", 20)).toBeGreaterThan(0.03);
  });

  it.each(["--mos-lift", "--mos-shadow-xs", "--mos-shadow-sm", "--mos-shadow-md"])("%s is gone 12px from the card", (name) => {
    expect(darkness(token(name), 12)).toBeLessThan(0.01);
    // ...and is still a shadow right under it.
    expect(darkness(token(name), 1)).toBeGreaterThan(0.02);
  });

  it.each(
    ["--mos-lift", "--mos-shadow-xs", "--mos-shadow-sm", "--mos-shadow-md"].flatMap((name) =>
      [':root[data-theme="dark"]', ':root:not([data-theme="light"])'].map((block) => [name, block]),
    ),
  )("%s in %s (dark) is gone 12px from the card", (name, block) => {
    const value = darkToken(name, block);
    expect(darkness(value, 12)).toBeLessThan(0.01);
    expect(darkness(value, 1)).toBeGreaterThan(0.02);
  });

  it.each([".mos-liquid", ".mos-glass", ".tile"])("%s uses the lift, not a shadow of its own", (selector) => {
    const body = rule(selector);
    expect(body).toContain("var(--mos-lift)");
    expect(body).not.toMatch(/\d+px \d+px -?\d+px[^;]*rgb\(0 0 0/);
  });

  it("keeps the pill of a switcher inside its track, which clips", () => {
    // The track has 4px of padding and scrolls sideways, so nothing may reach past 4px.
    for (const selector of ['.mos-segmented > [aria-current="page"]', '.mos-segmented > [aria-selected="true"]']) {
      const shadow = /box-shadow:\s*([^;]+);/.exec(rule(selector))?.[1] ?? "";
      expect(shadow).not.toBe("");
      expect(darkness(shadow, 4)).toBeLessThan(0.01);
    }
  });
});

describe("a dropdown draws its own arrow", () => {
  it("leaves room between the arrow and the rounded end of the field", () => {
    const body = rule(".mos-select:not([multiple]):not([size])");
    expect(body).toContain("appearance: none");
    expect(body).toContain("background-image: var(--mos-chevron)");
    expect(body).toContain("padding-right: 2.5rem");
    expect(body).toContain("background-position: right 0.875rem center");
    // Both themes colour the arrow.
    expect(css.match(/--mos-chevron:/g)?.length).toBe(3);
  });

  it("is what every Select carries", () => {
    const form = readFileSync(fileURLToPath(new URL("../../../packages/ui/src/form.tsx", import.meta.url)), "utf8");
    expect(form).toMatch(/<select className=\{cn\(control, "mos-select h-10", className\)\}/);
  });
});
