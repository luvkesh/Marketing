import { describe, expect, it } from "vitest";

import { AD_WAITING_TEXT, adRequestEntries } from "@/lib/ad-approvals";
import {
  accountCampaignsNote,
  accountCurrency,
  accountGoneNote,
  type AdDecision,
  type AdSpend,
  type AutomaticPause,
  campaignAccounts,
  dayMostOf,
  decisionKinds,
  draftBody,
  endsWhileLearning,
  historyOf,
  judgedLine,
  notOffered,
  spendTotalLine,
  stillLearningNote,
} from "@/lib/ads";
import { outcomeText } from "@/lib/approvals";

const form = (fields: Record<string, string>): FormData => {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) f.set(k, v);
  return f;
};

const launchWhy = {
  launch_rationale: "Clicks got cheaper after the first week.",
  launch_data_refs: "kpi:cpc",
  launch_kpi_key: "cpc",
  launch_direction: "decrease",
  launch_by: "20",
  launch_within_days: "7",
};

describe("disconnecting an ad account (A01)", () => {
  const account = { id: "a1", status: "connected", display_name: "Meta one" } as const;
  it("says a running campaign must be paused first", () => {
    const note = accountCampaignsNote(account, [
      { integration_account_id: "a1", status: "active" },
      { integration_account_id: "a2", status: "active" },
    ]);
    expect(note?.tone).toBe("warning");
    expect(note?.text).toMatch(/^1 running campaign on this account: pause it before you disconnect it\./);
  });
  it("says paused campaigns stay paused and can't be resumed here once it is gone", () => {
    const note = accountCampaignsNote(account, [{ integration_account_id: "a1", status: "paused" }]);
    expect(note?.tone).toBe("info");
    expect(note?.text).toBe(
      "1 paused campaign on this account. If you disconnect it, it stays paused on the platform, but this app can't resume it or read its spend until you reconnect.",
    );
    const two = accountCampaignsNote(account, [
      { integration_account_id: "a1", status: "paused" },
      { integration_account_id: "a1", status: "paused" },
    ]);
    expect(two?.text).toBe(
      "2 paused campaigns on this account. If you disconnect it, they stay paused on the platform, but this app can't resume them or read their spend until you reconnect.",
    );
  });
  it("speaks of one running campaign as it, of several as they (N3)", () => {
    const one = accountCampaignsNote(account, [{ integration_account_id: "a1", status: "active" }]);
    expect(one?.text).toContain("it would keep running on the platform, and this app could no longer pause it, read what it spends");
    expect(one?.text).not.toMatch(/\b(they|them)\b/);
    const gone = accountCampaignsNote({ ...account, status: "revoked" }, [{ integration_account_id: "a1", status: "paused" }]);
    expect(gone?.text).toBe(
      "This account is not connected, so this app can't pause, resume or read the spend of the 1 paused campaign on it. Reconnect it to control it again.",
    );
  });
  it("warns on a disconnected account that still has campaigns, and says nothing otherwise", () => {
    expect(accountCampaignsNote({ ...account, status: "revoked" }, [{ integration_account_id: "a1", status: "paused" }])?.tone).toBe(
      "danger",
    );
    expect(accountCampaignsNote(account, [{ integration_account_id: "a1", status: "draft" }])).toBeNull();
  });
  it("tells the campaign page the account is gone", () => {
    const gone = accountGoneNote({ status: "revoked", display_name: "Meta one" }, { status: "active" });
    expect(gone).toContain("The ad account Meta one is not connected (it was disconnected)");
    expect(gone).toContain("can no longer pause or resume this campaign");
    expect(accountGoneNote({ status: "connected", display_name: "Meta one" }, { status: "active" })).toBeNull();
    expect(accountGoneNote({ status: "revoked", display_name: "Meta one" }, { status: "draft" })).toBeNull();
  });
});

describe("an ended campaign (A02)", () => {
  it("offers no decision", () => {
    expect(decisionKinds("ended", false)).toEqual([]);
  });
});

describe("the ad approval card (A04)", () => {
  const accounts = new Map([["acc", { platform: "simulated_meta_ads", display_name: "Meta two" }]]);
  const label = (p: string) => (p === "simulated_meta_ads" ? "Simulated Meta Ads" : p);
  it("shows a launch in plain words: money formatted, the aim, the account and the days", () => {
    const rows = adRequestEntries(
      "ads.create_campaign",
      {
        campaign_key: "ad-1",
        name: "Meta two sales",
        objective: "OUTCOME_SALES",
        budget: { kind: "daily", amount_minor: 200000 },
        first_day: "2026-12-23",
        last_day: "2026-12-27",
        spend: { currency: "INR", total_minor: 1250000, per_day_minor: 250000 },
        activate: true,
      },
      { ad_campaign_id: "c1", integration_account_id: "acc", platform: "simulated_meta_ads", launch: 1 },
      accounts,
      label,
    );
    expect(rows).toEqual([
      ["Campaign", "Meta two sales"],
      ["Ad account", "Simulated Meta Ads: Meta two"],
      ["Aim", "Sales and bookings"],
      ["Budget", "₹2,000.00 a day"],
      ["Days", "23 Dec 2026 to 27 Dec 2026"],
      ["Most it can cost", "₹12,500.00 (at most ₹2,500.00 on any one day), set aside in your budgets"],
    ]);
    expect(JSON.stringify(rows)).not.toMatch(/minor|true|OUTCOME/);
  });
  it("shows a budget change against the old budget, naming the campaign", () => {
    const rows = adRequestEntries(
      "ads.budget_change",
      {
        campaign_ref: "123",
        budget: { kind: "daily", amount_minor: 300050, previous_minor: 150000, change_percent: 101 },
        first_day: "2026-12-23",
        last_day: "2026-12-27",
        spend: { currency: "INR", total_minor: 3000500 },
      },
      { ad_campaign_id: "c1", integration_account_id: "acc", ad_decision_id: "d1" },
      accounts,
      label,
      "Google search hills",
    );
    expect(rows).toContainEqual(["Campaign", "Google search hills"]);
    expect(rows).toContainEqual(["New budget", "₹3,000.50 a day (was ₹1,500.00 a day)"]);
    expect(rows).toContainEqual(["From", "23 Dec 2026 to 27 Dec 2026"]);
  });
  it("leaves other actions to the generic rows", () => {
    expect(adRequestEntries("content.publish", {}, {}, accounts, label)).toBeNull();
  });
  it("says an approved launch goes ahead shortly, not at a planned time", () => {
    const waiting = { state: "waiting" } as Parameters<typeof outcomeText>[0];
    expect(outcomeText(waiting, (s) => s, "ads.create_campaign").text).toBe(AD_WAITING_TEXT);
    expect(outcomeText(waiting, (s) => s, "content.publish").text).toMatch(/planned time/);
  });
});

describe("the Ads list (A06)", () => {
  it("names each account the campaigns run on, once", () => {
    const out = campaignAccounts(
      [{ integration_account_id: "m1" }, { integration_account_id: "g1" }, { integration_account_id: "m1" }],
      [
        { id: "m1", platform: "meta", display_name: "Meta one" },
        { id: "g1", platform: "google", display_name: "Google one" },
      ],
      (p) => p.toUpperCase(),
    );
    expect(out).toEqual([
      { id: "m1", label: "META: Meta one" },
      { id: "g1", label: "GOOGLE: Google one" },
    ]);
  });
});

describe("spend before the first read (A09)", () => {
  const spend: AdSpend = {
    currency: "INR",
    estimated_minor: 0,
    confirmed_minor: 0,
    spent_minor: 0,
    most_minor: 1500000,
    data_realm: "demo",
    last_read_at: null,
    days: [],
  };
  it("says not read yet rather than ₹0.00 once launched", () => {
    expect(spendTotalLine(spend, true)).toBe("Spend not read from the platform yet. It can cost at most ₹15,000.00.");
  });
  it("shows the figures once read, and before launch", () => {
    expect(spendTotalLine({ ...spend, last_read_at: "2026-12-23T10:00:00Z", spent_minor: 100 }, true)).toMatch(/^₹1\.00 spent/);
    expect(spendTotalLine(spend, false)).toMatch(/^₹0\.00 spent/);
  });
});

describe("the campaign's history (A10)", () => {
  it("puts the pauses no person decided between the decisions, by time", () => {
    const d = (id: string, at: string) => ({ id, created_at: at }) as AdDecision;
    const p: AutomaticPause = {
      requested_at: "2026-12-23T10:00:00Z",
      by: "budget",
      name: "Paid media",
      status: "executed",
      finished_at: "2026-12-23T10:01:00Z",
      reason: null,
    };
    const out = historyOf([d("launch", "2026-12-22T10:00:00Z"), d("resume", "2026-12-24T10:00:00Z")], [p]);
    expect(out.map((h) => (h.kind === "decision" ? h.d.id : `auto:${h.p.name}`))).toEqual(["launch", "auto:Paid media", "resume"]);
  });
});

describe("budget limits and currencies (A11, D01)", () => {
  const base = {
    name: "x",
    budget: "900000000000",
    currency: "INR",
    budget_kind: "daily",
    first_day: "2027-01-01",
    last_day: "2027-01-10",
    locations: "IN",
    ...launchWhy,
  };
  it("counts what a day may spend past a daily budget", () => {
    expect(dayMostOf("5/4")).toEqual([5, 4]);
    expect(dayMostOf("junk")).toEqual([1, 1]);
    expect(dayMostOf("1/2")).toEqual([1, 1]);
    // ₹90,000 crore a day for 10 days is within the limit, but Meta's 25% more is not.
    expect("error" in draftBody(form(base))).toBe(false);
    expect(draftBody(form({ ...base, day_most: "5/4" }))).toEqual({
      error: "That is more than any budget can hold (₹1,00,00,00,00,00,000.00). Write a smaller amount.",
    });
  });
  it("reads the ad account's currency from a mismatch", () => {
    expect(accountCurrency({ currency: "INR" }, "the ad account spends in INR, not USD")).toBe("INR");
    expect(accountCurrency(undefined, "the ad account spends in JPY, not USD")).toBe("JPY");
    expect(accountCurrency(undefined, "something else")).toBeNull();
  });
});

describe("settling in (A13)", () => {
  it("does not promise the settling-in restarts", () => {
    expect(stillLearningNote("active")).toBe(
      "While it settles in on the platform, only a pause changes the campaign. A new budget, creative or audience can be decided once it has settled in.",
    );
  });
});

describe("a campaign that ends while it settles in (A13)", () => {
  const short = { last_day: "2026-12-26", time_zone: "Asia/Kolkata" };
  it("knows when settling-in lasts to its last day or past it", () => {
    // Capped at the end of its last day: midnight starting 27 Dec in Kolkata.
    expect(endsWhileLearning({ ...short, learning_until: "2026-12-26T18:30:00Z" })).toBe(true);
    // Launched before the cap: settling-in past the last day.
    expect(endsWhileLearning({ ...short, learning_until: "2026-12-30T18:30:00Z" })).toBe(true);
    // Settled in at 6 pm on its last day: a few hours remain after it.
    expect(endsWhileLearning({ ...short, learning_until: "2026-12-26T12:30:00Z" })).toBe(false);
    expect(endsWhileLearning({ ...short, last_day: "2027-01-10", learning_until: "2026-12-30T18:30:00Z" })).toBe(false);
    expect(endsWhileLearning({ ...short, learning_until: null })).toBe(false);
  });
  it("says only a pause or a resume is possible, and promises no later change", () => {
    const note = stillLearningNote("active", true);
    expect(note).toBe(
      "It ends before it settles in on the platform, so it can only be paused or resumed: its budget, creative and who sees it stay as they are.",
    );
    expect(note).not.toMatch(/after|once it has settled/);
    expect(notOffered("active", "27 Dec 2026, 12:00 am", { group: true, ad: true, endsFirst: true })).toEqual([]);
    expect(notOffered("active", "27 Dec 2026, 12:00 am", { group: true, ad: true })).toHaveLength(1);
  });
  it("judges a decision whose days run past the last day on the campaign's own days", () => {
    expect(judgedLine("2026-12-31", "2026-12-26")).toBe(
      "Judged after 31 Dec 2026. The campaign ends on 26 Dec 2026, so only the numbers up to then count.",
    );
    // Its days end on the last day: as before.
    expect(judgedLine("2026-12-27", "2026-12-26")).toBe("Judged from the numbers after 27 Dec 2026.");
    expect(judgedLine("2026-12-20", "2027-01-31")).toBe("Judged from the numbers after 20 Dec 2026.");
  });
});
