import { createHash } from "node:crypto";

import { describe, expect, it } from "vitest";

import { HI_PAGES } from "@/lib/i18n/nav";
import { NAV } from "@/lib/nav";
import { checkDraw, checkProgram, entriesHash, giveawayFromForm, prizeWorth, timeLeft, windowDone } from "@/lib/giveaways";

const sha = (s: string) => createHash("sha256").update(s).digest("hex");

// Made by apps/api's mos.giveaways.draw (Python) for seed "ab" * 32 and comments c-1..c-7:
// the page's own check must agree with the code that drew.
const SEED = "ab".repeat(32);
const ENTRIES = Array.from({ length: 7 }, (_, i) => ({
  position: i + 1,
  name: "Pe***e",
  entry_hash: sha(`c-${i + 1}`),
  commented_at: "2026-12-28T08:00:00Z",
}));
const RECORD = {
  seed: SEED,
  seed_hash: "271a413bd339c5709fdceaec41f14f11e9fbfb5042d72d331c65f32b284cd09a",
  entries_hash: "293cefc6099d344d5c1f21c4c5a4a0b062855631021beb62f339d161da6b0e67",
  entries: ENTRIES,
  picks: [
    { round: 1, position: 7, name: "Asha", status: "set_aside" as const, set_aside_reason: "did not reply" },
    { round: 2, position: 6, name: "Ravi", status: "confirmed" as const, set_aside_reason: null },
    { round: 3, position: 5, name: "Neha", status: "picked" as const, set_aside_reason: null },
  ],
};

function form(values: Record<string, string>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(values)) f.set(k, v);
  return f;
}

describe("checking a draw again", () => {
  it("agrees with the code that drew", () => {
    expect(entriesHash(ENTRIES.map((e) => e.entry_hash))).toBe(RECORD.entries_hash);
    const check = checkDraw(RECORD);
    expect(check.status).toBe("ok");
    if (check.status === "ok") expect(check.checks.at(-1)).toBe("Round 3 picks entry 5.");
  });

  it("finds a secret, a list or a pick that was changed", () => {
    expect(checkDraw({ ...RECORD, seed: "cd".repeat(32) })).toMatchObject({ status: "failed", problem: expect.stringContaining("secret") });
    expect(checkDraw({ ...RECORD, entries: ENTRIES.slice(1).map((e, i) => ({ ...e, position: i + 1 })) })).toMatchObject({
      status: "failed",
      problem: expect.stringContaining("fingerprint"),
    });
    const moved = RECORD.picks.map((p) => (p.round === 2 ? { ...p, position: 1 } : p));
    expect(checkDraw({ ...RECORD, picks: moved })).toMatchObject({ status: "failed", problem: "Round 2 should have picked entry 6, not 1." });
  });

  it("waits for the draw before showing a secret", () => {
    expect(checkDraw({ ...RECORD, seed: null, entries_hash: null })).toEqual({ status: "not_drawn" });
  });

  it("gives a program with the record's own numbers", () => {
    const program = checkProgram(RECORD);
    expect(program).toContain(`seed = "${SEED}"`);
    expect(program).toContain("range(1, 7 + 1)");
    expect(program).toContain("range(1, 3 + 1)");
  });
});

describe("the giveaway form", () => {
  const FULL = {
    publication_id: "11111111-1111-4111-8111-111111111111",
    title: "Goa getaway giveaway",
    prize: "Two nights in Goa",
    prize_value: "25,000",
    currency: "INR",
    opens_at: "2026-12-28T10:00",
    closes_at: "2027-01-04T18:00",
    keyword: " #goa ",
    winners: "2",
    excluded: "@staff, partner",
    min_mentions: "1",
  };

  it("reads times on the brand's clock and money in minor units", () => {
    const parsed = giveawayFromForm(form(FULL), "Asia/Kolkata");
    expect("body" in parsed).toBe(true);
    if (!("body" in parsed)) return;
    expect(parsed.body).toMatchObject({
      opens_at: "2026-12-28T10:00:00+05:30",
      closes_at: "2027-01-04T18:00:00+05:30",
      prize_value_minor: 2_500_000,
      keyword: "#goa",
      winners: 2,
      min_mentions: 1,
      excluded: ["staff", "partner"],
      tax_paid_by: "brand",
      residency: "India",
    });
  });

  it("refuses an unreadable worth or a missing time instead of guessing", () => {
    expect(giveawayFromForm(form({ ...FULL, prize_value: "lots" }), "Asia/Kolkata")).toHaveProperty("error");
    expect(giveawayFromForm(form({ ...FULL, closes_at: "" }), "Asia/Kolkata")).toHaveProperty("error");
    const free = giveawayFromForm(form({ ...FULL, prize_value: "" }), "Asia/Kolkata");
    expect("body" in free && free.body.prize_value_minor).toBeNull();
  });
});

describe("time on the clock", () => {
  const now = new Date("2026-12-28T10:00:00Z");
  it("says what is left in plain words", () => {
    expect(timeLeft("2026-12-30T14:00:00Z", now)).toBe("2 days 4 hours left");
    expect(timeLeft("2026-12-28T10:40:00Z", now)).toBe("40 minutes left");
    expect(timeLeft("2026-12-28T09:00:00Z", now)).toBeNull();
    expect(windowDone("2026-12-28T09:00:00Z", "2026-12-28T11:00:00Z", now)).toBe(0.5);
  });
});

describe("the page", () => {
  it("is in the menu, in Hindi too", () => {
    expect(NAV.some((n) => n.segment === "giveaways" && n.label === "Lucky Draw")).toBe(true);
    expect(HI_PAGES.giveaways).toBeTruthy();
  });
});

describe("a prize's worth", () => {
  it("leaves out paise on a whole amount only", () => {
    expect(prizeWorth(2_500_000, "INR")).toBe("₹25,000");
    expect(prizeWorth(129_950, "INR")).toBe("₹1,299.50");
  });
});
