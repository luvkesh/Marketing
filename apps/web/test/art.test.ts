import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { ART, GOAL_ART, NAV_ART, PAGE_ART, STEP_ART, actionBrand, artSrc, pageArtUrl } from "@/lib/art";
import { channelLogoDataUrl } from "@/lib/channel-brands";
import { NAV, NAV_GROUPS } from "@/lib/nav";
import { QUICK_GOALS, STEPS } from "@/lib/onboarding";

const pub = fileURLToPath(new URL("../public", import.meta.url));
const pages = fileURLToPath(new URL("../app/o/[org]/b/[brand]/", import.meta.url));
const file = (src: string) => `${pub}${src}`;

describe("gold and emerald 3D icons", () => {
  it("has a small WebP file for every listed icon", () => {
    for (const name of ART) {
      const path = file(artSrc(name));
      expect(existsSync(path), name).toBe(true);
      // Pages stay fast: each icon is a few kilobytes.
      expect(statSync(path).size, name).toBeLessThan(24_000);
      // A real WebP picture ("RIFF....WEBP").
      expect(readFileSync(path).subarray(8, 12).toString("latin1"), name).toBe("WEBP");
    }
  });

  it("ships no icon that is not listed, so unused files do not pile up", () => {
    const listed = new Set<string>(ART);
    const files = readdirSync(file("/art/icons")).filter((f) => f.endsWith(".webp"));
    for (const f of files) expect(listed.has(f.replace(/\.webp$/, "")), f).toBe(true);
    expect(files.length).toBe(ART.length);
  });

  it("has the small menu size for every menu icon, the pages inside a group included", () => {
    for (const item of [...NAV, ...NAV_GROUPS]) {
      const name = item.icon ? NAV_ART[item.icon] : PAGE_ART[(item as { segment: string }).segment];
      const path = file(artSrc(name!, true));
      expect(existsSync(path), name).toBe(true);
      expect(statSync(path).size, name).toBeLessThan(6_000);
    }
  });

  it("gives each page in the Plan menu its own picture, so neighbours can be told apart", () => {
    const plan = NAV.filter((item) => item.group === "plan").map((item) => PAGE_ART[item.segment]);
    expect(new Set(plan).size, plan.join(", ")).toBe(plan.length);
  });

  it("gives every menu page and every brand page an icon", () => {
    for (const item of NAV) expect(PAGE_ART[item.segment], item.segment).toBeTruthy();
    const routes = readdirSync(pages, { withFileTypes: true })
      // "[...missing]" is the brand's not-found catch-all, not a page.
      .filter((d) => d.isDirectory() && !d.name.startsWith("[") && existsSync(`${pages}${d.name}/page.tsx`))
      .map((d) => d.name);
    for (const segment of routes) expect(PAGE_ART[segment], segment).toBeTruthy();
  });

  it("gives every setup step and quick goal an icon", () => {
    for (const step of STEPS) expect(STEP_ART[step.key], step.key).toBeTruthy();
    expect(STEP_ART.done).toBe("party-popper");
    for (const goal of QUICK_GOALS) expect(GOAL_ART[goal.name], goal.name).toBeTruthy();
  });

  it("builds the page's CSS value, and none for a page without one", () => {
    expect(pageArtUrl("campaigns")).toBe('url("/art/icons/rocket.webp")');
    expect(pageArtUrl("nowhere")).toBeUndefined();
    // A page about one brand's product shows that brand's official logo.
    expect(pageArtUrl("whatsapp")).toBe(`url("${channelLogoDataUrl("whatsapp")}")`);
    expect(pageArtUrl("listing")).toBe(`url("${channelLogoDataUrl("google")}")`);
    expect(pageArtUrl(undefined)).toBeUndefined();
  });

  it("shows WhatsApp's logo for the WhatsApp actions only", () => {
    expect(actionBrand("whatsapp.broadcast")).toBe("whatsapp");
    expect(actionBrand("whatsapp.reply")).toBe("whatsapp");
    expect(actionBrand("email.send")).toBeNull();
  });
});
