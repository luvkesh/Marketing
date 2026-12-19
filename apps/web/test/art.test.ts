import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { ART, GOAL_ART, NAV_ART, PAGE_ART, STEP_ART, artSrc, pageArtUrl } from "@/lib/art";
import { NAV, NAV_GROUPS } from "@/lib/nav";
import { QUICK_GOALS, STEPS } from "@/lib/onboarding";

const pub = fileURLToPath(new URL("../public", import.meta.url));
const pages = fileURLToPath(new URL("../app/o/[org]/b/[brand]/", import.meta.url));
const file = (src: string) => `${pub}${src}`;

describe("gold and emerald icons", () => {
  it("has a small SVG file for every listed icon", () => {
    for (const name of ART) {
      const path = file(artSrc(name));
      expect(existsSync(path), name).toBe(true);
      // Pages stay fast: each icon is a few kilobytes.
      expect(statSync(path).size, name).toBeLessThan(8_000);
      // Self-contained: no scripts or outside links inside an image.
      const svg = readFileSync(path, "utf8");
      expect(svg, name).not.toMatch(/<script|href=|url\((?!#)/);
    }
  });

  it("ships no icon that is not listed, so unused files do not pile up", () => {
    const listed = new Set<string>(ART);
    const files = readdirSync(file("/art/icons")).filter((f) => f.endsWith(".svg"));
    for (const f of files) expect(listed.has(f.replace(/\.svg$/, "")), f).toBe(true);
    expect(files.length).toBe(ART.length);
  });

  it("has an icon for every menu entry", () => {
    for (const item of [...NAV, ...NAV_GROUPS]) {
      if (item.icon) expect(NAV_ART[item.icon], item.icon).toBeTruthy();
    }
  });

  it("gives every menu page and every brand page an icon", () => {
    for (const item of NAV) expect(PAGE_ART[item.segment], item.segment).toBeTruthy();
    const routes = readdirSync(pages, { withFileTypes: true })
      .filter((d) => d.isDirectory() && existsSync(`${pages}${d.name}/page.tsx`))
      .map((d) => d.name);
    for (const segment of routes) expect(PAGE_ART[segment], segment).toBeTruthy();
  });

  it("gives every setup step and quick goal an icon", () => {
    for (const step of STEPS) expect(STEP_ART[step.key], step.key).toBeTruthy();
    expect(STEP_ART.done).toBe("party-popper");
    for (const goal of QUICK_GOALS) expect(GOAL_ART[goal.name], goal.name).toBeTruthy();
  });

  it("builds the page's CSS value, and none for a page without one", () => {
    expect(pageArtUrl("campaigns")).toBe('url("/art/icons/rocket.svg")');
    expect(pageArtUrl("nowhere")).toBeUndefined();
    expect(pageArtUrl(undefined)).toBeUndefined();
  });
});
