import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

/** Library rules from the round-two visual hunt, read from the files (not the linked package). */
const read = (path: string) => readFileSync(fileURLToPath(new URL(`../../../packages/ui/src/${path}`, import.meta.url)), "utf8");
const strip = (css: string) => css.replace(/\/\*[\s\S]*?\*\//g, "");

describe("library parts", () => {
  it("hides the currency name in a narrow field instead of squeezing it to a sliver", () => {
    const css = strip(read("css/currency.css"));
    expect(css).toMatch(/\.mos-currency-field \{\s*container-type: inline-size;/);
    expect(css).toMatch(/@container \(max-width: 12rem\) \{\s*\.mos-currency-field \.mos-currency-code ~ \.mos-currency-name \{\s*display: none;/);
  });

  it("gives focus back to the currency field, and keeps its list out of the Tab order", () => {
    const tsx = read("currency-picker.tsx");
    expect(tsx).toContain("onCloseAutoFocus");
    expect(tsx).toContain("field.current?.focus()");
    expect(tsx).toMatch(/role="listbox"[^>]*tabIndex=\{-1\}/);
  });

  it("keeps each Segmented label on one line, whole in its pill", () => {
    const tsx = read("choice.tsx");
    const segmented = tsx.slice(tsx.indexOf("export function Segmented"));
    expect(segmented).toMatch(/data-slot="segmented-option"[\s\S]*?shrink-0[^"]*whitespace-nowrap/);
    // Its track scrolls, so whole pills never spill out of the card.
    expect(segmented).toContain("mos-scroll-x");
    expect(strip(read("styles.css"))).toMatch(/\.mos-scroll-x \{[^}]*overflow-x: auto;/);
  });

  it("draws a FieldGroup inside a card or glass flat (no box in a box)", () => {
    const css = strip(read("styles.css"));
    const rule = css.match(/:is\(\.mos-liquid, \.mos-glass\) \[data-slot="field-group"\] \{([^}]*)\}/)?.[1] ?? "";
    expect(rule).toMatch(/background: none/);
    expect(rule).toMatch(/box-shadow: none/);
    expect(rule).toMatch(/border: 0/);
  });

  it("draws the drops as plain rows inside their band, under the one card lift", () => {
    const css = strip(read("css/drops.css"));
    const band = css.match(/\.mos-drops \{([^}]*)\}/)?.[1] ?? "";
    expect(band).toContain("box-shadow: var(--mos-lift)");
    const row = css.match(/\.mos-drop \{([^}]*)\}/)?.[1] ?? "";
    expect(row).not.toMatch(/background:|border:/);
  });

  it("draws no box inside AI search's top panel", () => {
    const css = strip(read("css/ai-search.css"));
    expect(css).toMatch(/\.ais-hero \.ais-glass \{[^}]*background: none/);
    expect(css).toMatch(/\.ais-hero \[data-slot="empty-state"\] \{[^}]*background: none/);
    // Five assistants: one row or 3 + 2, never auto-fit (4 + 1).
    expect(css).not.toMatch(/\.ais-assistants \{[^}]*auto-fit/);
  });

  it("leaves room for focus rings and shadows in an open Disclosure", () => {
    const tsx = read("disclosure.tsx");
    expect(tsx).toMatch(/Collapsible\.Content className="-mx-2 -mb-3 [^"]*overflow-clip px-2 pb-3/);
    // Not overflow-clip-margin: Safari lacks it.
    expect(tsx.replace(/\{\/\*[\s\S]*?\*\/\}/g, "")).not.toContain("overflow-clip-margin");
  });

  it("never dims the week's Plan button", () => {
    const css = strip(read("css/calendar.css"));
    for (const m of css.matchAll(/\.cal-week-add \{([^}]*)\}/g)) expect(m[1]).not.toContain("opacity");
  });

  it("starts picture tiles from the top, and gives four to six of them even rows", () => {
    const css = strip(read("css/setup.css"));
    expect(css.match(/\n\.mos-picture \{([^}]*)\}/)?.[1]).toContain("justify-content: flex-start");
    expect(css).toMatch(/\.mos-picture-grid\[data-count="6"\] \{\s*grid-template-columns: repeat\(6/);
    expect(read("setup.tsx")).toContain("data-count={options.length}");
  });

  it("darkens the words on every tone's tint, in light and both dark blocks", () => {
    const css = read("styles.css");
    for (const name of ["--mos-info-strong", "--mos-danger-strong", "--mos-success-strong", "--mos-warning-strong"]) {
      expect(css.match(new RegExp(`${name}:`, "g")), name).toHaveLength(3);
    }
    const display = read("display.tsx");
    expect(display).toContain("bg-info/10 text-info-strong");
    expect(display).toContain("bg-danger/10 text-danger-strong");
    expect(display).toContain("bg-success/10 text-success-strong");
    expect(display).toContain("bg-warning/10 text-warning-strong");
  });
});
