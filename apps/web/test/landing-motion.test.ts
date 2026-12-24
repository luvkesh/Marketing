import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { JOURNEY } from "@/lib/site-story";

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");
const css = read("../../../packages/ui/src/css/landing-motion.css");
const page = read("../app/page.tsx");

/** The CSS with comments removed, split at the motion block and at the first keyframes. */
const code = css.replace(/\/\*[\s\S]*?\*\//g, "");
const guard = code.indexOf("@media (prefers-reduced-motion: no-preference)");
const keyframes = code.indexOf("@keyframes");
const before = code.slice(0, guard);
const inside = code.slice(guard, keyframes);

describe("landing page motion", () => {
  it("is on the page", () => {
    expect(page).toContain('import "@mos/ui/css/landing-motion.css";');
  });

  it("moves nothing for a visitor who turned motion off", () => {
    expect(guard).toBeGreaterThan(-1);
    expect(keyframes).toBeGreaterThan(guard);
    // Before the guard: only the plain look. No animation, and no tall pinned layout.
    expect(before).not.toMatch(/animation|view-timeline|\d+vh/);
    // After the keyframes: only keyframes.
    expect(code.slice(keyframes).replace(/@keyframes[\s\S]*?\n}\n/g, "").trim()).toBe("");
  });

  it("pins and drives sections only where the browser has scroll timelines", () => {
    const supports = inside.indexOf("@supports (animation-timeline: view())");
    expect(supports).toBeGreaterThan(-1);
    // The only thing above the first @supports is the hero's time-based entrance.
    expect(inside.slice(0, supports)).not.toMatch(/sticky|vh|animation-timeline/);
  });

  it("animates only what the browser can move without laying the page out again", () => {
    const animated = [...code.slice(keyframes).matchAll(/^\s+([a-z-]+):/gm)].map((m) => m[1]);
    expect(new Set(animated)).toEqual(
      new Set([
        "opacity",
        "transform",
        "filter",
        "translate",
        // The hub's rings turning (a transform, like translate).
        "rotate",
        "clip-path",
        "color",
        "background",
        // Paint only, never layout: the shine on gradient words.
        "background-position",
      ]),
    );
  });

  it("keeps the blur-to-sharp reveal for one moment only (owner: it was over used)", () => {
    const blurred = [...code.slice(keyframes).matchAll(/@keyframes ([a-z-]+) \{[^@]*?blur\(/g)].map((m) => m[1]);
    expect(blurred).toEqual(["sgm-reveal"]);
    const story = read("../components/landing-story.tsx");
    const uses = [page, story, read("../components/landing-showcase.tsx"), read("../components/landing-pricing.tsx")]
      .join("\n")
      .match(/\bsgm-reveal\b/g);
    expect(uses).toHaveLength(1);
  });

  it("takes every colour from the landing tokens, so light and dark both follow", () => {
    const colours = [...code.matchAll(/(?:^|[\s:])(#[0-9a-f]{3,8})\b/gim)].map((m) => m[1]);
    expect(colours).toEqual([]);
  });

  it("lights one step pill per step, by the step's own timeline", () => {
    for (const { id } of JOURNEY) {
      expect(code).toContain(`[data-step="${id}"]:not(a) { view-timeline: --sgm-${id} block; }`);
      expect(code).toContain(`a[data-step="${id}"] { animation-timeline: --sgm-${id}; }`);
    }
  });

  it("opens every headline mask before the headline is all on screen (owner: clipped headings)", () => {
    // A wipe that finished at "cover 32%" left a headline that stopped low in the window cut
    // through its last line. The mask has to end inside "entry".
    for (const name of ["sgm-zoom", "sgm-pin-title"]) {
      const rule = inside.match(new RegExp(`\\.${name} \\{([^}]*)\\}`));
      expect(rule, name).not.toBeNull();
      expect(rule?.[1]).toContain("animation-timeline: view();");
      expect(rule?.[1]).toMatch(/animation-range: entry \d+% entry 100%;/);
    }
    // The open mask still reaches past the box for descenders.
    const zoom = code.match(/@keyframes sgm-zoom \{[\s\S]*?\n\}/)?.[0] ?? "";
    expect(zoom).toMatch(/to \{[^}]*clip-path: inset\(-0\.35em/);
  });

  it("starts the slam no wider than the window (the long 'everywhere' title)", () => {
    const slam = code.match(/@keyframes sgm-slam \{[\s\S]*?\n\}/)?.[0] ?? "";
    const scale = Number(slam.match(/from \{[^}]*scale\(([\d.]+)\)/)?.[1]);
    expect(scale).toBeGreaterThan(1);
    expect(scale).toBeLessThanOrEqual(1.1);
  });
});
