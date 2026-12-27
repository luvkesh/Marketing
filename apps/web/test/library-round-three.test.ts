import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { segmentedWraps } from "../../../packages/ui/src/choice";

/** Library rules from the round-three re-check, read from the files (not the linked package). */
const read = (path: string) => readFileSync(fileURLToPath(new URL(`../../../packages/ui/src/${path}`, import.meta.url)), "utf8");
const strip = (css: string) => css.replace(/\/\*[\s\S]*?\*\//g, "");
const styles = strip(read("styles.css"));

describe("switchers on a phone (r5-03, r5-08)", () => {
  it("keeps short options on one line, and lets long labels or hints wrap", () => {
    const short = [
      { value: "post", label: "A post" },
      { value: "picture", label: "A picture" },
    ];
    expect(segmentedWraps(short)).toBe(false);
    expect(segmentedWraps([...short, { value: "x", label: "All brands, including ones added later" }])).toBe(true);
    expect(segmentedWraps([{ value: "a", label: "A", hint: "One line" }])).toBe(true);
    expect(segmentedWraps(short, true)).toBe(true);
    expect(segmentedWraps([{ value: "x", label: "All brands, including ones added later" }], false)).toBe(false);
  });

  it("the team's brand switch and the AI permissions 'For' switch ask to wrap", () => {
    const access = readFileSync(fileURLToPath(new URL("../components/brand-access.tsx", import.meta.url)), "utf8");
    const autonomy = readFileSync(fileURLToPath(new URL("../app/o/[org]/b/[brand]/autonomy/page.tsx", import.meta.url)), "utf8");
    expect(access).toMatch(/legend=\{legend\}[\s\S]{0,120}\bwrap\b/);
    expect(autonomy).toMatch(/legend="For"\s+wrap/);
  });

  it("one phone rule for tab rows: one line that scrolls, with a fading edge, never a forced wrap", () => {
    const phone = styles.match(/@media \(max-width: 639\.98px\) \{\s*\.mos-segmented > a,[\s\S]*?\n\}/)?.[0] ?? "";
    expect(phone).not.toBe("");
    expect(phone).not.toContain("flex-wrap");
    expect(styles).toMatch(/\.mos-segmented:not\(\.mos-segmented-wrap\),\s*\.mos-scroll-x \{\s*animation: mos-edge-fade/);
    expect(styles).toMatch(/@keyframes mos-edge-fade/);
    // The opt-in wrap reads left to right.
    expect(styles).toMatch(/\.mos-segmented-wrap \{[^}]*justify-content: flex-start;/);
  });
});

describe("an empty date field still looks like a field (r5-04)", () => {
  it("shows a muted dd/mm/yyyy or hh:mm while it is empty and not being typed in", () => {
    expect(styles).toMatch(/\.mos-date\[data-empty\]:not\(:focus\) \{\s*background-image: var\(--mos-date-empty\);/);
    expect(styles).toMatch(/\.mos-date\[type="time"\]\[data-empty\]:not\(:focus\) \{\s*background-image: var\(--mos-time-empty\);/);
    // Light, dark and the system's dark theme each have their muted colour.
    expect(styles.match(/--mos-date-empty:/g)).toHaveLength(3);
    expect(styles).toContain("dd/mm/yyyy");
  });
});

describe("the ticked bar inside the list's card (r6-04)", () => {
  it("is flat: a hairline above, no box of its own; the floating bar keeps its frame", () => {
    const css = strip(read("css/ticked-bar.css"));
    const bar = css.match(/\.mos-ticked-bar \{[^}]*\}/)?.[0] ?? "";
    expect(bar).toContain("border-top:");
    expect(bar).not.toMatch(/border-radius|border: 1px/);
    expect(css).toMatch(/\.mos-ticked-float \{[^}]*border-radius: 999px;[^}]*border: 1px solid/);
  });
});
