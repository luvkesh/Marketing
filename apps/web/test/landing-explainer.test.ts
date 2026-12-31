import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { playbackNote } from "@/components/landing-explainer";
import { PROOFS } from "@/lib/landing-demos";
import { EXPLAIN } from "@/lib/site-explainers";

const ROOT = join(__dirname, "..");
const read = (path: string) => readFileSync(join(ROOT, path), "utf8");
const PAGE = read("app/page.tsx");
const DEMOS = read("components/landing-demos.tsx");
const EXPLAINER = read("components/landing-explainer.tsx");
const CSS = readFileSync(join(ROOT, "..", "..", "packages", "ui", "src", "css", "landing-explainer.css"), "utf8");

/** How many moments each demo's own script plays (useBeat in components/landing-demos.tsx). */
const SCRIPT_LENGTH = {
  setup: 4,
  control: 4,
  create: 3,
  daily: 3,
  publish: 2,
  results: PROOFS.length,
  plan: 3,
  ads: 3,
  markets: 3,
} as const;

describe("landing page examples explain themselves (owner, 2026-12-27: interactions optional)", () => {
  it("has the same number of sentences as each demo plays moments", () => {
    for (const [id, beats] of Object.entries(EXPLAIN)) {
      expect(beats.length, id).toBe(SCRIPT_LENGTH[id as keyof typeof SCRIPT_LENGTH]);
    }
  });

  it("keeps each sentence short enough to read while it is lit, and on screen long enough to read", () => {
    for (const [id, beats] of Object.entries(EXPLAIN)) {
      for (const b of beats) {
        expect(b.say.length, `${id}: ${b.say}`).toBeLessThanOrEqual(130);
        // About 15 characters a second, and never under three seconds.
        expect(b.ms, `${id}: ${b.say}`).toBeGreaterThanOrEqual(Math.max(3000, (b.say.length / 15) * 1000 - 500));
      }
    }
  });

  // Owner, 2026-12-31 ("still to wordy"): the home page keeps three examples. The other six stay
  // in the code, off the page, each still following its script.
  const ON_HOME = ["plan", "daily", "results"];

  it("puts the home page's examples beside their sentences, and every demo follows its script", () => {
    const used = [...PAGE.matchAll(/beats=\{EXPLAIN\.(\w+)\}/g)].map((m) => m[1]);
    expect(used.sort()).toEqual([...ON_HOME].sort());
    expect(DEMOS.match(/useBeat\(/g)?.length).toBe(Object.keys(EXPLAIN).length);
  });

  it("plays once, never in a loop, and hands the example over on a visitor's own touch or key", () => {
    expect(EXPLAINER).toContain('setState("done")');
    expect(EXPLAINER).not.toMatch(/setInterval/);
    expect(EXPLAINER).toContain("onPointerDownCapture={takeOver}");
    expect(EXPLAINER).toContain("onKeyDownCapture={takeOver}");
    // A visitor who asked for less motion is never played to without pressing Play.
    expect(EXPLAINER).toContain("!lessMotion()");
  });

  it("always offers a way to stop it, or to play it again", () => {
    expect(EXPLAINER).toMatch(/Pause/);
    expect(EXPLAINER).toMatch(/Play it again/);
    expect(playbackNote("playing")).toMatch(/Touch the example to try it yourself/);
    expect(playbackNote("waiting")).not.toMatch(/Playing/);
  });

  it("moves only inside prefers-reduced-motion: no-preference", () => {
    const outside = CSS.replace(/@media \(prefers-reduced-motion: no-preference\) \{[\s\S]*?\n\}/g, "");
    expect(outside).not.toMatch(/animation:|@keyframes|transition:\s*transform/);
  });

  it("asks each question in one line, and opens its answer on a press (owner, 2026-12-29: too content heavy)", () => {
    expect(PAGE).toContain('className="sgt-faq"');
    expect(PAGE).toContain("<details");
    expect(PAGE).toContain("<summary>{f.question}</summary>");
  });

  it("draws every example as an Apple-style tile: headline on top, one line under it (owner, 2026-12-29)", () => {
    const explainers = PAGE.match(/<Explainer\b/g)?.length ?? 0;
    const tiles = PAGE.match(/<Explainer\s+tile\b/g)?.length ?? 0;
    expect(explainers).toBe(ON_HOME.length);
    expect(tiles).toBe(explainers);
    expect(PAGE).toContain('import "@mos/ui/css/landing-tiles.css";');
    // Every tile's sentences stay in the page for screen readers; only the lit one shows.
    expect(EXPLAINER).toContain('className="sgx-caption"');
  });

  it("moves the tiles only inside prefers-reduced-motion: no-preference", () => {
    const tiles = readFileSync(join(ROOT, "..", "..", "packages", "ui", "src", "css", "landing-tiles.css"), "utf8");
    const outside = tiles.replace(/@media \(prefers-reduced-motion: no-preference\) \{[\s\S]*?\n\}/g, "");
    expect(outside).not.toMatch(/animation:|@keyframes|transition:/);
  });
});
