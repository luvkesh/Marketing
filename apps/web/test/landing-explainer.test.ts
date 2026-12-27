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

  it("puts every example on the page beside its sentences, and every demo follows its script", () => {
    for (const id of Object.keys(EXPLAIN)) expect(PAGE, id).toContain(`beats={EXPLAIN.${id}}`);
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

  it("opens every answer, with nothing to press to read it", () => {
    expect(PAGE).not.toContain("<details");
    expect(PAGE).toContain('className="sg-faq');
  });
});
