import { describe, expect, it } from "vitest";

import {
  adAccounts,
  audienceLine,
  budgetLine,
  changeLine,
  creativeLabel,
  decisionBody,
  decisionKinds,
  changeBody,
  draftBody,
  expectedLine,
  interestsValue,
  learning,
  notOffered,
  observedLine,
  audienceRefused,
  campaignRefName,
  namesByRef,
  overCampaigns,
  platformTerms,
  refsLine,
  refsOf,
  spendCheckLine,
} from "@/lib/ads";
import { attentionItems } from "@/lib/attention";

const form = (fields: Record<string, string>): FormData => {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) f.set(k, v);
  return f;
};

const why = (prefix = "", over: Record<string, string> = {}): Record<string, string> => ({
  [`${prefix}rationale`]: "Clicks got cheaper after the first week.",
  [`${prefix}data_refs`]: "kpi:cpc, kpi:cpc,\nspend:0193",
  [`${prefix}kpi_key`]: "cpc",
  [`${prefix}direction`]: "decrease",
  [`${prefix}by`]: "20",
  [`${prefix}within_days`]: "7",
  ...over,
});

describe("ads", () => {
  it("offers only connected accounts on platforms that make paid campaigns", () => {
    const accounts = [
      { id: "1", platform: "simulated_meta_ads", status: "connected", display_name: "Meta" },
      { id: "2", platform: "simulated_meta_ads", status: "revoked", display_name: "Old" },
      { id: "3", platform: "simulated_linkedin", status: "connected", display_name: "Page" },
    ];
    const connectors = [
      { platform: "simulated_meta_ads", actions: ["ads.create_campaign", "ads.pause"] },
      { platform: "simulated_linkedin", actions: ["social.publish"] },
    ];
    expect(adAccounts(accounts, connectors).map((a) => a.id)).toEqual(["1"]);
  });

  it("says a budget and an expected outcome in words", () => {
    expect(budgetLine({ budget_kind: "daily", budget_minor: 200_000, currency: "INR" })).toBe("₹2,000.00 a day");
    expect(budgetLine({ budget_kind: "lifetime", budget_minor: 2_000_000, currency: "INR" })).toBe("₹20,000.00 in total");
    expect(expectedLine({ kpi_key: "cpc", direction: "decrease", change_percent: 20, within_days: 7 })).toBe(
      "Cost per click goes down by 20% within 7 days",
    );
    expect(expectedLine({ kpi_key: "ctr", direction: "at_least", target: "1.5", within_days: 1 })).toBe("Click rate is at least 1.5 within 1 day");
    // A key with no plain name keeps the registry key, as before.
    expect(expectedLine({ kpi_key: "xyz", direction: "at_most", target: "2", within_days: 3 })).toBe("XYZ is at most 2 within 3 days");
  });

  it("shows what happened, or why it is unavailable", () => {
    expect(observedLine(null)).toBeNull();
    expect(
      observedLine({
        after: { value: "0.95" },
        before: { value: "1.20" },
        change_percent: "-20.83",
        met: true,
        classification: "calculated",
      }),
    ).toEqual({ text: "0.95 (was 1.20, -20.83%): achieved, calculated", tone: "success" });
    expect(observedLine({ after: { value: "14.00" }, met: false, classification: "calculated" })).toEqual({
      text: "14.00: not achieved, calculated",
      tone: "danger",
    });
    expect(observedLine({ after: { value: null, reason: "no spend read" }, met: null, reason: null })?.text).toBe(
      "Unavailable: no spend read",
    );
  });

  it("shows a money KPI's target and results in the campaign's currency", () => {
    expect(expectedLine({ kpi_key: "cpc", direction: "at_most", target: "12.50", within_days: 7 }, "INR")).toBe(
      "Cost per click is at most ₹12.50 within 7 days",
    );
    // Not money: as written, whatever the currency.
    expect(expectedLine({ kpi_key: "ctr", direction: "at_least", target: "1.5", within_days: 1 }, "INR")).toBe(
      "Click rate is at least 1.5 within 1 day",
    );
    expect(
      observedLine(
        {
          kpi_key: "cpc",
          after: { value: "0.95", unit: "currency" },
          before: { value: "1.20", unit: "currency" },
          change_percent: "-20.83",
          met: true,
          classification: "calculated",
        },
        "INR",
      )?.text,
    ).toBe("₹0.95 (was ₹1.20, -20.83%): achieved, calculated");
  });

  it("reads refs once each, trimmed", () => {
    expect(refsOf(" kpi:cpc, kpi:cpc,\nspend:1 ,, ")).toEqual(["kpi:cpc", "spend:1"]);
    // People read what a decision rests on in words; the refs stay how the form names them.
    expect(refsLine(["kpi:cpc", "ad_campaign:c-1", "spend:a", "spend:b", "calculation:x"], "c-1")).toBe(
      "Cost per click, this campaign, 2 days of ad spend, a saved calculation",
    );
    expect(refsLine(["ad_campaign:c-2", "odd"], "c-1")).toBe("odd, another campaign");
  });

  it("builds a draft with its launch decision, money in minor units", () => {
    const body = draftBody(
      form({
        integration_account_id: "acc",
        adaptation_id: "ad",
        name: " Monsoon ",
        objective: "",
        hypothesis: "Saved posts bring cheap clicks.",
        kpi_key: "cpc",
        locations: "IN, in",
        languages: "en",
        age_min: "21",
        age_max: "45",
        budget_kind: "daily",
        budget: "2,000.50",
        currency: "inr",
        first_day: "2090-01-01",
        last_day: "2090-01-14",
        ...why("launch_", { launch_direction: "at_most", launch_by: "12.50" }),
      }),
    );
    expect(body).toMatchObject({
      name: "Monsoon",
      budget_minor: 200_050,
      currency: "INR",
      budget_kind: "daily",
      audience: { locations: ["IN", "in"], age_min: 21, age_max: 45, languages: ["en"] },
      launch: {
        data_refs: ["kpi:cpc", "spend:0193"],
        expected_outcome: { kpi_key: "cpc", direction: "at_most", target: "12.50", within_days: 7 },
      },
    });
    expect("objective" in body).toBe(false);
    expect("destination_url" in body).toBe(false);
    const linked = draftBody(form({ budget: "2000", currency: "INR", locations: "IN", destination_url: " https://example.com/hills ", ...why("launch_") }));
    expect(linked).toMatchObject({ destination_url: "https://example.com/hills" });
    expect(draftBody(form({ budget: "20.123", currency: "INR" }))).toEqual({
      error: "Write the budget as an amount in INR, such as 2000.",
    });
  });

  it("says what is wrong with a draft in plain words before the API sees it", () => {
    const base = { budget: "2000", currency: "INR", locations: "IN", first_day: "2090-01-01", last_day: "2090-01-14", ...why("launch_") };
    expect(draftBody(form({ ...base, age_min: "60", age_max: "20" }))).toEqual({
      error: "The youngest age must be at most the oldest.",
    });
    expect(draftBody(form({ ...base, locations: "India, XX1" }))).toEqual({
      error: "“India” is not a place. Pick a country, a state or a city.",
    });
    expect(draftBody(form({ ...base, destination_url: "http://example.com" }))).toEqual({
      error: "The link must start with https:// and have no spaces.",
    });
    expect(draftBody(form({ ...base, budget: "999999999999.99" }))).toEqual({
      error: "That is more than any budget can hold (₹1,00,00,00,00,00,000.00). Write a smaller amount.",
    });
    // Past what a number holds exactly, it is still "too large", not "not an amount".
    const tooLarge = { error: "That is more than any budget can hold (₹1,00,00,00,00,00,000.00). Write a smaller amount." };
    expect(draftBody(form({ ...base, budget: "99999999999999" }))).toEqual(tooLarge);
    expect(changeBody(form({ version: "4", budget: "99,999,999,999,999" }), "INR")).toEqual(tooLarge);
    expect(decisionBody(form({ kind: "budget_change", version: "3", budget: "99999999999999", ...why() }), "INR")).toEqual(tooLarge);
    expect(draftBody(form({ ...base, budget: "-5" }))).toEqual({ error: "Write the budget as an amount in INR, such as 2000." });
  });

  it("says which part of an audience the platform refused", () => {
    expect(audienceRefused({ refused: ["Google Ads ad groups take no languages here"] })).toBe(
      "The platform does not take that audience: Google Ads ad groups take no languages here.",
    );
    expect(audienceRefused({})).toBeNull();
    expect(audienceRefused("text")).toBeNull();
  });

  it("changes a draft with only what was filled in", () => {
    expect(changeBody(form({ version: "4", destination_url: " https://example.com/x ", budget: "" }), "INR")).toEqual({
      version: 4,
      destination_url: "https://example.com/x",
    });
    expect(changeBody(form({ version: "4", budget: "1,0" }), "INR")).toEqual({
      error: "Write the budget as an amount in INR, such as 2000.",
    });
    expect(changeBody(form({ version: "4", first_day: "2090-02-01", last_day: "2090-01-01" }), "INR")).toEqual({
      error: "The last day is before the first.",
    });
  });

  it("refuses a decision without a measure it can be judged by", () => {
    expect(decisionBody(form({ kind: "pause", version: "3", ...why("", { by: "twenty" }) }), "INR")).toEqual({
      error: "Say by how many percent, as a whole number.",
    });
    expect(decisionBody(form({ kind: "pause", version: "3", ...why("", { direction: "at_most", by: "cheap" }) }), "INR")).toEqual({
      error: "Give the value it should reach, such as 85.50.",
    });
    expect(decisionBody(form({ kind: "pause", version: "3", ...why("", { within_days: "0" }) }), "INR")).toEqual({
      error: "Give the days, from 1 to 90.",
    });
  });

  it("sends a new budget only with a budget change", () => {
    const pause = decisionBody(form({ kind: "pause", version: "3", budget: "999", ...why() }), "INR");
    expect(pause).toMatchObject({ kind: "pause", version: 3, expected_outcome: { change_percent: 20 } });
    expect("budget_minor" in pause).toBe(false);
    expect(decisionBody(form({ kind: "budget_change", version: "3", budget: "2500", ...why() }), "INR")).toMatchObject({
      budget_minor: 250_000,
    });
    expect(decisionBody(form({ kind: "budget_change", version: "3", budget: "", ...why() }), "INR")).toEqual({
      error: "Write the new budget as an amount in INR, such as 2500.",
    });
  });

  it("sends new creative or a new audience only with its decision", () => {
    expect(decisionBody(form({ kind: "creative_swap", version: "3", ...why() }), "INR")).toEqual({
      error: "Choose the approved creative the new ad shows.",
    });
    const swap = decisionBody(form({ kind: "creative_swap", version: "3", adaptation_id: "a2", aud_locations: "IN", ...why() }), "INR");
    expect(swap).toMatchObject({ kind: "creative_swap", adaptation_id: "a2" });
    expect("audience" in swap).toBe(false);
    const change = decisionBody(
      form({ kind: "audience_change", version: "3", aud_locations: "IN, AE", aud_age_min: "25", aud_age_max: "44", aud_genders: "female", ...why() }),
      "INR",
    );
    expect(change).toMatchObject({ audience: { locations: ["IN", "AE"], age_min: 25, age_max: 44, genders: ["female"], languages: [] } });
    expect("adaptation_id" in change).toBe(false);
    expect(decisionBody(form({ kind: "audience_change", version: "3", aud_locations: " ", ...why() }), "INR")).toEqual({
      error: "Pick at least one place, such as India.",
    });
  });

  it("says whom an ad group reaches in plain words", () => {
    expect(audienceLine({ locations: ["IN", "AE"], age_min: 25, age_max: 44, genders: ["female"] })).toBe(
      "In India, United Arab Emirates · ages 25 to 44 · women",
    );
    expect(
      audienceLine({ locations: ["IN"], age_min: 18, age_max: 65, genders: [], languages: ["en", "hi"], interests: [{ id: "1", name: "Travel" }] }),
    ).toBe("In India · ages 18 to 65+ · everyone · speaking English, Hindi · interested in Travel");
    // Codes no name is known for, and interests without a name, are shown as they are.
    expect(audienceLine({ locations: ["1234"], languages: ["6"], interests: [{ id: "6003" }] })).toBe(
      "In 1234 · ages 18 to 65+ · everyone · speaking 6 · interested in 6003",
    );
    expect(audienceLine(null)).toBe("No places · ages 18 to 65+ · everyone");
  });

  it("keeps an audience's interests when the rest of it changes", () => {
    const current = { locations: ["IN"], interests: [{ id: "6003", name: "Travel" }] };
    const body = decisionBody(
      form({ kind: "audience_change", version: "3", aud_locations: "IN, AE", aud_languages: "en", aud_interests: interestsValue(current), ...why() }),
      "INR",
    );
    expect(body).toMatchObject({ audience: { locations: ["IN", "AE"], languages: ["en"], interests: [{ id: "6003", name: "Travel" }] } });
    const none = decisionBody(form({ kind: "audience_change", version: "3", aud_locations: "IN", aud_interests: "not json", ...why() }), "INR");
    expect("interests" in (none as { audience: object }).audience).toBe(false);
  });

  it("says what each decision changes", () => {
    const creative = (text: string) => ({ channel: "instagram", format: "feed_post", copy: { text } });
    const creatives = new Map([
      ["a1", creative("Old words")],
      ["a2", creative("New words")],
    ]);
    expect(changeLine({ kind: "creative_swap", change: { adaptation_id: "a2", previous_adaptation_id: "a1" } }, "INR", creatives)).toBe(
      "A new ad shows Instagram feed post: New words (was Instagram feed post: Old words)",
    );
    expect(changeLine({ kind: "creative_swap", change: { adaptation_id: "a9" } }, "INR")).toBe("A new ad shows other approved creative");
    expect(
      changeLine({ kind: "audience_change", change: { audience: { locations: ["AE"], age_min: 25 }, previous: { locations: ["IN"] } } }, "INR"),
    ).toBe("Now reaches In United Arab Emirates · ages 25 to 65+ · everyone (was In India · ages 18 to 65+ · everyone)");
    expect(changeLine({ kind: "budget_change", change: { previous_minor: 200000, budget_minor: 250000, budget_kind: "daily" } }, "INR")).toBe(
      "₹2,000.00 to ₹2,500.00 a day",
    );
    expect(changeLine({ kind: "pause", change: {} }, "INR")).toBeNull();
  });

  it("says in plain words why the creative or audience can't change now", () => {
    expect(notOffered("active", "8 Jan 2090", { group: true, ad: true })).toEqual([
      "The creative and who sees it can change once the platform has learned, after 8 Jan 2090.",
    ]);
    expect(notOffered("active", null, { group: true, ad: true })).toEqual([]);
    expect(notOffered("paused", null, { group: true })).toEqual([
      "The creative can't be changed here: no ad was made here for this campaign.",
    ]);
    expect(notOffered("active", null, {})).toEqual([
      "Who sees it can't be changed here: no ad group was made here for this campaign.",
    ]);
    expect(notOffered("ended", null, {})).toEqual([]);
    expect(platformTerms("simulated_meta_ads").group).toBe("Meta calls this an ad set.");
    expect(platformTerms("google_ads").group).toBe("Google Ads calls this an ad group.");
  });

  it("offers the decisions the campaign can take now", () => {
    expect(decisionKinds("active", true)).toEqual(["pause"]);
    expect(decisionKinds("active", false)).toEqual(["pause", "budget_change"]);
    expect(decisionKinds("paused", false)).toEqual(["resume", "budget_change"]);
    expect(decisionKinds("draft", false)).toEqual([]);
    expect(decisionKinds("ended", false)).toEqual([]);
    expect(decisionKinds("active", false, { group: true, ad: true })).toEqual(["pause", "budget_change", "creative_swap", "audience_change"]);
    expect(decisionKinds("paused", false, { group: true })).toEqual(["resume", "budget_change", "audience_change"]);
    expect(decisionKinds("active", true, { group: true, ad: true })).toEqual(["pause"]);
    const now = new Date("2090-01-05T00:00:00Z");
    expect(learning({ status: "active", learning_until: "2090-01-08T00:00:00Z" }, now)).toBe(true);
    expect(learning({ status: "paused", learning_until: "2090-01-08T00:00:00Z" }, now)).toBe(true);
    expect(learning({ status: "active", learning_until: "2090-01-01T00:00:00Z" }, now)).toBe(false);
    expect(learning({ status: "active", learning_until: null }, now)).toBe(false);
    // An ended campaign no longer settles in, whatever its date says (N1).
    expect(learning({ status: "ended", learning_until: "2090-01-08T00:00:00Z" }, now)).toBe(false);
    expect(learning({ status: "cancelled", learning_until: "2090-01-08T00:00:00Z" }, now)).toBe(false);
  });

  it("names creative by channel, format and its first words", () => {
    expect(creativeLabel({ channel: "linkedin", format: "post", copy: { text: "Five hill stations" } })).toBe(
      "LinkedIn post: Five hill stations",
    );
    expect(creativeLabel({ channel: "instagram", format: "feed_post", copy: { text: "x".repeat(80) } })).toBe(
      `Instagram feed post: ${"x".repeat(59)}…`,
    );
  });
});

describe("spend checks", () => {
  const day = {
    reported_minor: 410_000,
    allowed_minor: 250_000,
    over_minor: 160_000,
    currency: "INR",
    campaigns: [
      { campaign_ref: "120", reported_minor: 410_000, allowed_minor: 250_000, over_minor: 160_000, reserved: true, kind: "estimated" as const },
      { campaign_ref: "121", reported_minor: 5_000, allowed_minor: 0, over_minor: 0, reserved: false, kind: "estimated" as const },
      { campaign_ref: "122", reported_minor: 7_000, allowed_minor: 0, over_minor: 7_000, reserved: false, kind: "confirmed" as const },
    ],
  };

  it("says what a day reported, was allowed and spent past it, by campaign", () => {
    expect(spendCheckLine(day)).toBe("₹4,100.00 reported, ₹2,500.00 allowed: ₹1,600.00 over");
    expect(overCampaigns(day)).toEqual([
      "Campaign no. 120: ₹1,600.00 over",
      "Campaign no. 122: ₹70.00 over (made on the platform itself, so nothing was set aside for it here)",
    ]);
    const names = namesByRef([
      { platform_ref: "120", name: "Toy trains" },
      { platform_ref: null, name: "Not launched" },
    ]);
    expect(overCampaigns(day, names)[0]).toBe("Toy trains: ₹1,600.00 over");
  });

  it("says what each number is when one campaign's unused allowance does not offset another's excess", () => {
    // tester-d #1: one campaign ₹40,595.39 against ₹625.00, another ₹189.45 against ₹2,500.00.
    const mixed = { reported_minor: 4_078_484, allowed_minor: 312_500, over_minor: 3_997_039, currency: "INR" };
    expect(spendCheckLine(mixed)).toBe(
      "₹40,784.84 reported and ₹3,125.00 allowed for all its campaigns. ₹39,970.39 over: what the campaigns below spent past what each was allowed.",
    );
  });

  it("names a platform campaign by our name, else by its id's trailing number", () => {
    const names = namesByRef([{ platform_ref: "customers/1/campaigns/7", name: "Hill search" }]);
    expect(campaignRefName("customers/1/campaigns/7", names)).toBe("Hill search");
    expect(campaignRefName("customers/5231822284/campaigns/20059666201", names)).toBe("campaign no. 20059666201");
    expect(campaignRefName("120201520211657001", names)).toBe("campaign no. 120201520211657001");
  });

  it("puts open alerts first on the home page, three at most", () => {
    const accounts = [{ id: "a", display_name: "Paid social", platform: "simulated_meta_ads", status: "connected" }];
    const alert = (n: number, kind = "estimated") => ({
      id: `s${n}`,
      integration_account_id: "a",
      day: `2090-01-0${n}`,
      currency: "INR",
      over_minor: 160_000,
      kind,
    });
    const items = attentionItems([], accounts, "/o/x/b/y", undefined, [alert(1), alert(2, "confirmed"), alert(3), alert(4), alert(5)]);
    expect(items.map((i) => i.key)).toEqual(["spend-s1", "spend-s2", "spend-s3", "spend-more"]);
    expect(items[0]!.text).toBe(
      "Paid social (Simulated Meta Ads) spent ₹1,600.00 past what was reserved on 1 Jan (estimated: the platform may still revise it).",
    );
    expect(items[1]!.text).toBe("Paid social (Simulated Meta Ads) spent ₹1,600.00 past what was reserved on 2 Jan.");
    expect(items[3]!.text).toBe("2 more days spent past what was reserved.");
    expect(items.every((i) => i.href === "/o/x/b/y/ads#spend-checks" && i.tone === "danger")).toBe(true);
    expect(attentionItems([], accounts, "/o/x/b/y")).toEqual([]);
  });
});
