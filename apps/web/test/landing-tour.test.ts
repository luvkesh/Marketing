import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { tourStatus } from "@/components/landing-tour";

const SRC = readFileSync(join(__dirname, "..", "components", "landing-tour.tsx"), "utf8");

describe("landing page audio tour", () => {
  it("never says Playing when the sound could not play (t1-7)", () => {
    const base = { paused: false, finished: false, failed: false, last: false };
    expect(tourStatus(base)).toBe("Playing");
    expect(tourStatus({ ...base, failed: true })).toBe("Read the words, then scroll on");
    expect(tourStatus({ ...base, failed: true, last: true })).toBe("Read the words. That's the tour.");
    expect(tourStatus({ ...base, failed: true, paused: true })).toBe("Paused");
    expect(tourStatus({ ...base, finished: true })).toBe("Scroll on for the next part");
    // A failed tour offers to try the sound again instead of a Pause button.
    expect(SRC).toContain('aria-label="Try the sound again"');
  });

  it("closes without moving the page, and only takes focus back from inside the player (t1-1)", () => {
    expect(SRC).toContain("opener.current?.focus({ preventScroll: true })");
    expect(SRC).toMatch(/panel\.current\?\.contains\(document\.activeElement\)/);
    expect(SRC).not.toMatch(/opener\.current\?\.focus\(\)/);
  });

  it("leaves an Escape that a dialog used to that dialog (t1-4)", () => {
    expect(SRC).toContain("e.defaultPrevented");
    expect(SRC).toContain('closest("[role=dialog],[role=alertdialog]")');
  });

  it("makes room at the page's end as tall as the player (t1-8)", () => {
    expect(SRC).toContain("new ResizeObserver");
    expect(SRC).toContain("data-tour-room");
  });
});
