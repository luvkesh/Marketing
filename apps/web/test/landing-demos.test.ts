import { existsSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import {
  BUDGET_DAYS,
  BUDGET_MAX,
  BUDGET_MIN,
  BUDGET_STEP,
  BUSINESSES,
  CONTROL_ROWS,
  FORMATS,
  GOALS,
  PROOFS,
  PUBLISH_CHANNELS,
  PUBLISH_STAGES,
  TONES,
  VOICE_SAMPLES,
  exampleSpend,
  examplePlan,
  mayIncrease,
  publishStage,
  rupees,
} from "@/lib/landing-demos";

describe("landing page interactive examples", () => {
  it("plans a month for every business and goal, one item a day at most, inside four weeks", () => {
    for (const b of BUSINESSES) {
      for (const g of GOALS) {
        const plan = examplePlan(b.id, g.id);
        expect(plan.length).toBeGreaterThanOrEqual(6);
        const days = plan.map((p) => p.day);
        expect(new Set(days).size).toBe(days.length);
        expect(Math.min(...days)).toBeGreaterThanOrEqual(1);
        expect(Math.max(...days)).toBeLessThanOrEqual(28);
        for (const p of plan) expect(p.title).not.toMatch(/undefined|\$\{/);
      }
    }
    expect(examplePlan("hotel", "sales")).not.toEqual(examplePlan("travel", "sales"));
    expect(examplePlan("hotel", "sales")).not.toEqual(examplePlan("hotel", "visits"));
  });

  it("shows the picture that goes out with most posts, each a real file, rarely the same twice", () => {
    for (const b of BUSINESSES) {
      for (const g of GOALS) {
        const plan = examplePlan(b.id, g.id);
        const pictures = plan.flatMap((p) => (p.picture ? [p.picture] : []));
        expect(pictures.length).toBeGreaterThan(plan.length / 2);
        for (const pic of pictures) {
          expect(pic.src).toMatch(new RegExp(`^/landing/plan/${b.id}-[a-z]+\\.webp$`));
          expect(existsSync(join(__dirname, "..", "public", pic.src))).toBe(true);
          expect(pic.alt.length).toBeGreaterThan(10);
        }
        const uses = new Map<string, number>();
        for (const pic of pictures) uses.set(pic.src, (uses.get(pic.src) ?? 0) + 1);
        expect(Math.max(...uses.values())).toBeLessThanOrEqual(2);
      }
    }
  });

  it("has a different draft for every voice and channel, with no prices or promises", () => {
    const all = TONES.flatMap((t) => FORMATS.map((f) => VOICE_SAMPLES[t.id][f.id]));
    expect(new Set(all).size).toBe(TONES.length * FORMATS.length);
    for (const text of all) expect(text).not.toMatch(/₹|\d|guarantee|cheapest|best/i);
  });

  it("moves every channel to confirmed live, one after another", () => {
    const last = PUBLISH_STAGES.length - 1;
    expect(PUBLISH_CHANNELS.map((_, i) => publishStage(0, i))).toEqual(PUBLISH_CHANNELS.map(() => 0));
    expect(publishStage(2, 0)).toBeGreaterThan(publishStage(2, 2));
    const end = last + PUBLISH_CHANNELS.length - 1;
    expect(PUBLISH_CHANNELS.map((_, i) => publishStage(end, i))).toEqual(PUBLISH_CHANNELS.map(() => last));
  });

  it("never spends past the limit, whatever the limit", () => {
    for (let limit = BUDGET_MIN; limit <= BUDGET_MAX; limit += BUDGET_STEP) {
      for (let day = 0; day <= BUDGET_DAYS; day++) {
        const { spent, wanted, held } = exampleSpend(limit, day);
        expect(Number.isInteger(spent)).toBe(true);
        expect(spent).toBeLessThanOrEqual(limit);
        expect(held).toBe(wanted > limit);
      }
      expect(exampleSpend(limit, BUDGET_DAYS).spent).toBe(limit);
      expect(mayIncrease(limit, limit, 1)).toBe(false);
      expect(mayIncrease(limit, 0, limit)).toBe(true);
    }
    expect(rupees(150000)).toBe("₹1,50,000");
  });

  it("shows a missing number as not available, never as zero", () => {
    const missing = PROOFS.filter((p) => p.kind === "Not available");
    expect(missing).toHaveLength(1);
    for (const p of missing) expect(p.value).not.toMatch(/\d/);
    for (const p of PROOFS) expect(p.source.length * p.how.length).toBeGreaterThan(0);
  });

  it("keeps replies with a person in every mode", () => {
    const replies = CONTROL_ROWS.find((r) => r.id === "replies");
    expect(replies?.locked).toBeTruthy();
    expect(new Set(Object.values(replies?.then ?? {})).size).toBe(1);
  });
});
