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
  MARKETS,
  MARKET_SLIP,
  checkMarketVersion,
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
    // Saturdays and Sundays are planned too (owner, 2026-12-20: "we are showing a 24x7x365 team").
    for (const b of BUSINESSES) {
      for (const g of GOALS) {
        const days = new Set(examplePlan(b.id, g.id).map((p) => p.day));
        for (const weekend of [6, 7, 13, 14, 20, 21, 27, 28]) expect(days.has(weekend), `${b.id} ${g.id} day ${weekend}`).toBe(true);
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

  it("gives each goal its own posts: different words and, nearly always, different pictures", () => {
    for (const b of BUSINESSES) {
      const plans = GOALS.map((g) => examplePlan(b.id, g.id));
      for (const plan of plans) for (const p of plan) if (p.picture) expect(p.post, `${b.id} day ${p.day}`).toBeDefined();
      for (let i = 0; i < plans.length; i++) {
        for (let j = i + 1; j < plans.length; j++) {
          const a = plans[i]!;
          const c = plans[j]!;
          const headlines = new Set(a.map((p) => p.post?.headline));
          expect(c.filter((p) => p.post && headlines.has(p.post.headline)).length).toBeLessThanOrEqual(1);
        }
      }
      // More sales and More enquiries side by side share at most one picture (owner, 2026-12-20:
      // "more sales and more enquiries are having the same content").
      const [sales, enquiries] = plans;
      const salesPics = new Set(sales!.map((p) => p.picture?.src));
      const shared = new Set(enquiries!.filter((p) => p.picture && salesPics.has(p.picture.src)).map((p) => p.picture!.src));
      expect(shared.size).toBeLessThanOrEqual(1);
      for (const p of plans.flat()) if (p.post) expect(JSON.stringify(p.post)).not.toMatch(/₹|\d|guarantee|cheapest|best (deal|price)|\bfree\b/i);
    }
  });

  it("sets words on pictures in several designed looks, with a joined carousel and reels", () => {
    for (const b of BUSINESSES) {
      for (const g of GOALS) {
        const plan = examplePlan(b.id, g.id);
        // At least three different looks a month, and a carousel or a reel in every month.
        expect(new Set(plan.flatMap((p) => (p.post ? [p.post.look] : []))).size).toBeGreaterThanOrEqual(3);
        expect(plan.some((p) => p.format !== "post")).toBe(true);
        for (const p of plan) {
          if (p.post?.look === "poster" || p.post?.look === "outline") expect(p.post.word ?? p.post.headline).not.toBe("");
          if (p.format === "reel") {
            expect(p.scenes).toHaveLength(3);
            for (const s of p.scenes ?? []) {
              expect(s.caption.length).toBeGreaterThan(2);
              expect(s.caption).not.toMatch(/₹|\d|guarantee|cheapest|\bfree\b/i);
              expect(existsSync(join(__dirname, "..", "public", s.picture.src))).toBe(true);
            }
          }
        }
      }
      // The carousel: five slides over one wide picture; a cut word carries on into the next.
      const carousel = examplePlan(b.id, "sales").find((p) => p.format === "carousel");
      expect(carousel?.slides).toHaveLength(5);
      expect(carousel?.picture?.src).toBe(`/landing/plan/${b.id}-pano.webp`);
      const slides = carousel?.slides ?? [];
      expect(slides.slice(1).some((w) => /^[a-z]/.test(w))).toBe(true);
      expect(/^[A-Z]/.test(slides[0] ?? "")).toBe(true);
    }
  });

  it("checks each market version: prices in the market's currency, figures kept", () => {
    expect(new Set(MARKETS.map((m) => m.language)).size).toBeGreaterThanOrEqual(4);
    expect(MARKETS.some((m) => m.currency.code !== "INR")).toBe(true);
    for (const m of MARKETS) {
      expect(m.places.length).toBeGreaterThan(0);
      expect(checkMarketVersion(m, m.text).every((c) => c.ok), m.id).toBe(true);
    }
    const dubai = MARKETS.find((m) => m.id === "dubai")!;
    const slip = checkMarketVersion(dubai, MARKET_SLIP);
    expect(slip.find((c) => c.id === "prices")?.ok).toBe(false);
    expect(slip.find((c) => c.id === "prices")?.detail).toContain("not in AED");
    expect(checkMarketVersion(dubai, "Kerala this weekend.").every((c) => c.ok)).toBe(false);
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

  it("shows the working for a calculated number, and the working adds up", () => {
    for (const p of PROOFS.filter((x) => x.kind === "Calculated")) {
      const m = /₹([\d,]*\d) spent ÷ ([\d,]*\d) enquiries = ₹([\d,]*\d)/.exec(p.how);
      expect(m, p.id).not.toBeNull();
      const [spend, count, result] = [m?.[1], m?.[2], m?.[3]].map((n) => Number((n ?? "").replaceAll(",", "")));
      expect(Math.round((spend ?? 0) / (count ?? 1))).toBe(result);
      expect(p.value).toBe(`₹${m?.[3] ?? ""}`);
    }
  });

  it("keeps replies with a person in every mode", () => {
    const replies = CONTROL_ROWS.find((r) => r.id === "replies");
    expect(replies?.locked).toBeTruthy();
    expect(new Set(Object.values(replies?.then ?? {})).size).toBe(1);
  });
});
