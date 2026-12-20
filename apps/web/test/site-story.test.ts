import { existsSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { CHANNEL_BRANDS } from "@/lib/channel-brands";
import { FEATURES } from "@/lib/site";
import { CHAPTERS, POWERS, STEPS, TEAM, VERSUS } from "@/lib/site-showcase";
import { DEMANDS, EVERYWHERE, HUB, PROBLEMS, PROOF, monthYear } from "@/lib/site-story";

const ROOT = join(__dirname, "..");
const CONNECTORS = join(ROOT, "..", "api", "src", "mos", "connectors");
const icon = (name: string) => existsSync(join(ROOT, "public", "art", "icons", `${name}.webp`));

describe("landing page story: problem, then fix", () => {
  it("draws every channel with its official logo or a 3D picture", () => {
    for (const c of [...EVERYWHERE, ...HUB]) {
      if (c.logo) expect(Object.keys(CHANNEL_BRANDS), c.name).toContain(c.logo);
      else expect(c.icon && icon(c.icon), c.name).toBe(true);
    }
  });

  it("names in the fix only channels the app publishes to, each by its connector", () => {
    for (const h of HUB) expect(existsSync(join(CONNECTORS, h.connector)), h.name).toBe(true);
    // The problem may name channels the app does not post to; the fix may not.
    const fix = HUB.map((h) => h.name);
    for (const missing of ["LinkedIn", "YouTube", "X", "Threads", "Text messages"]) expect(fix).not.toContain(missing);
  });

  it("uses only public research, each with its publisher, title, month, sample and link", () => {
    expect(PROOF.length).toBeGreaterThan(0);
    for (const p of PROOF) {
      expect(p.url, p.says).toMatch(/^https:\/\/[a-z0-9.-]+\.[a-z]{2,}\//);
      expect(p.publisher && p.title && p.sample, p.says).toBeTruthy();
      expect(p.date).toMatch(/^20\d\d-(0[1-9]|1[0-2])$/);
      expect(monthYear(p.date)).toMatch(/^[A-Z][a-z]+ 20\d\d$/);
    }
  });

  it("keeps figures in the research cards only, and claims nothing it cannot back", () => {
    const ours = JSON.stringify([DEMANDS, EVERYWHERE, HUB, PROBLEMS, TEAM, POWERS, VERSUS, STEPS, CHAPTERS]);
    expect(ours).not.toMatch(/\d+\s?%|guarantee|customers love|trusted by|testimonial|fortune 500/i);
  });

  it("says the problem each of the five jobs fixes", () => {
    for (const f of FEATURES) expect(PROBLEMS[f.art].length, f.art).toBeGreaterThan(10);
  });
});
