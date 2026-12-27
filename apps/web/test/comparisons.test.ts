import { describe, expect, it } from "vitest";

import {
  campaignName,
  changeLabel,
  plainReason,
  changeTone,
  csvField,
  moneyCsv,
  rowLabel,
  spendCoverage,
  whyMissing,
  type CampaignMoney,
  type Compared,
  type MoneySummary,
} from "@/lib/comparisons";

const v = (value: string | null, unit = "currency", currency: string | null = "INR") => ({
  value,
  status: value === null ? "unavailable" : "ok",
  unit,
  currency,
  classification: value === null ? "unavailable" : "measured",
  reason: value === null ? "No ad spend was recorded in these days." : null,
});

describe("changes in words", () => {
  it("says which way and how much, and never colours a missing change", () => {
    const up = { change: v("50.0", "percent", null), movement: "up" as const, better: true };
    expect(changeLabel(up)).toBe("Up 50%");
    expect(changeTone(up)).toBe("success");
    const down = { change: v("-12.5", "percent", null), movement: "down" as const, better: false };
    expect(changeLabel(down)).toBe("Down 12.5%");
    expect(changeTone(down)).toBe("danger");
    expect(changeLabel({ change: v("0.0", "percent", null), movement: "flat", better: null })).toBe("No change");
    const none = { change: v(null, "percent", null), movement: "unknown" as const, better: null };
    expect(changeLabel(none)).toBe("No comparison");
    expect(changeTone(none)).toBe("neutral");
  });

  it("names money figures in plain words", () => {
    expect(rowLabel({ kind: "sales", key: "sales:INR", currency: "INR" }, ["INR"])).toBe("Sales after refunds (INR)");
    expect(rowLabel({ kind: "roas", key: "roas:last_touch", currency: null }, ["INR"])).toBe(
      "Sales for every ₹1 spent on ads (Last visit)",
    );
    // No money row yet (no sales, no spend): the org's currency, not a fixed ₹.
    expect(rowLabel({ kind: "roas", key: "roas:last_touch", currency: null }, [], "USD")).toBe(
      "Sales for every $1 spent on ads (Last visit)",
    );
    expect(campaignName({ campaign_id: null, name: "" })).toBe("Ads not in a campaign");
    expect(plainReason("missing input: conversions (1 of 7 rows)")).toBe(
      "Not every account sent what this number needs for these days.",
    );
    expect(plainReason("no data for this scope and period")).toBe("No readings for these days.");
  });
});

describe("the money spreadsheet", () => {
  it("names the period a reason is for, gives a shared reason once, and marks sample data", () => {
    const gone = v(null);
    expect(whyMissing(gone, gone)).toBe("Both periods: No ad spend was recorded in these days.");
    expect(whyMissing(gone, v("1.00"))).toBe("These days: No ad spend was recorded in these days.");
    expect(whyMissing(v("1.00"), v("2.00"))).toBe("");
    const compared = {
      days: 7,
      first_day: "2026-12-06",
      last_day: "2026-12-12",
      before_first_day: "2026-11-29",
      before_last_day: "2026-12-05",
      time_zone: "Asia/Kolkata",
      data_realm: "demo",
      rows: [
        { key: "orders:INR", kind: "orders", currency: "INR", now: v("228", "count", null), before: v("200", "count", null), change: v("14.0", "percent", null), movement: "up", better: true },
      ],
    } as Compared;
    const campaigns = { data_realm: "demo", model: "last_touch", lines: [], notes: [] } as unknown as CampaignMoney;
    // A count of orders carries no currency, in its label or its currency cell.
    expect(moneyCsv(compared, campaigns).split("\r\n")[1]).toBe("compared,Orders,,228,200,14.0,measured,,sample");
  });

  it("keeps numbers unformatted, leaves missing cells empty with why, and never runs formulas", () => {
    const compared = {
      days: 7,
      first_day: "2026-12-06",
      last_day: "2026-12-12",
      before_first_day: "2026-11-29",
      before_last_day: "2026-12-05",
      time_zone: "Asia/Kolkata",
      data_realm: "live",
      rows: [
        {
          key: "spend:INR",
          kind: "spend",
          currency: "INR",
          now: v("200.00"),
          before: v(null),
          change: v(null, "percent", null),
          movement: "unknown",
          better: null,
        },
      ],
    } as Compared;
    const campaigns = {
      method: "campaign_money@1",
      days: 7,
      first_day: "2026-12-06",
      last_day: "2026-12-12",
      time_zone: "Asia/Kolkata",
      data_realm: "live",
      model: "last_touch",
      lookback_days: 30,
      notes: [],
      lines: [
        {
          campaign_id: "c",
          name: "=HYPERLINK(\"x\")",
          currency: "INR",
          spend: v("300.00"),
          sales: v("600.00"),
          roas: v("2.00", "ratio", null),
          profit: v("-180.00"),
          orders: 1,
          channels: ["meta_ads"],
        },
      ],
    } as CampaignMoney;
    const lines = moneyCsv(compared, campaigns).split("\r\n");
    expect(lines[0]).toBe(
      "section,figure,currency,2026-12-06 to 2026-12-12,2026-11-29 to 2026-12-05,change_percent,kind_of_number,why_missing,data",
    );
    // The value is there for these days: the reason belongs to the period before, and says so.
    expect(lines[1]).toBe("compared,Ad spend (INR),INR,200.00,,,measured,Before: No ad spend was recorded in these days.,real");
    expect(lines[4]).toBe(`by_campaign,"'=HYPERLINK(""x"")",INR,300.00,600.00,2.00,-180.00,1,Last visit,,real`);
    expect(csvField("-180.00")).toBe("-180.00");
    expect(csvField("@sum")).toBe("'@sum");
    // Text that only starts like a negative number is still a formula (DDE payload).
    expect(csvField("-2+3+cmd|' /C calc'!A0")).toBe("'-2+3+cmd|' /C calc'!A0");
    expect(csvField("-1e3")).toBe("'-1e3");
    expect(csvField("\t=1")).toBe("'\t=1");
    expect(csvField("-7")).toBe("-7");
  });

  it("writes what else the Money page shows: sales per channel, spend split, AI use and customers", () => {
    const compared = {
      days: 30,
      first_day: "2026-11-22",
      last_day: "2026-12-21",
      before_first_day: "2026-10-23",
      before_last_day: "2026-11-21",
      time_zone: "Asia/Kolkata",
      data_realm: "demo",
      rows: [],
    } as unknown as Compared;
    const campaigns = { data_realm: "demo", model: "last_touch", lines: [], notes: [] } as unknown as CampaignMoney;
    const summary: MoneySummary = {
      data_realm: "demo",
      currencies: ["INR"],
      spend: [{ currency: "INR", confirmed_minor: 10_250_452, estimated_minor: 940_428 }],
      ai_cost: [],
      customers: { new: 175, returning: 30, orders_without_customer: 0 },
      roas: [
        { model: "first_touch", by_channel: [{ channel: "meta_ads", value: v("9.99", "ratio", null) }] },
        { model: "last_touch", by_channel: [{ channel: "meta_ads", value: v("5.12", "ratio", null) }] },
      ],
    };
    const lines = moneyCsv(compared, campaigns, "INR", summary).split("\r\n");
    // No orders: the page's empty "Sales after refunds" row is in the file too.
    expect(lines).toContain("compared,Sales after refunds,,,,,unavailable,Both periods: No orders from your own shop in either period.,sample");
    expect(lines).toContain("roas_by_channel,Sales for every ₹1 spent on Meta Ads (Last visit),,5.12,measured,,sample");
    expect(lines.some((l) => l.includes("9.99"))).toBe(false);
    expect(lines).toContain("spend_split,Ad spend confirmed,INR,102504.52,measured,,sample");
    expect(lines).toContain("spend_split,Ad spend still an estimate,INR,9404.28,estimated,,sample");
    expect(lines).toContain("ai_use,AI cost,,,unavailable,Sample numbers count no AI use.,sample");
    expect(lines).toContain("customers,New customers,,175,measured,,sample");
    expect(lines).toContain("customers,Returning customers,,30,measured,,sample");
  });

  it("writes what the page says beside the numbers: why a change is missing, partial spend, AI per customer, links and blocked crediting", () => {
    const compared = {
      days: 7,
      first_day: "2026-12-17",
      last_day: "2026-12-23",
      before_first_day: "2026-12-10",
      before_last_day: "2026-12-16",
      time_zone: "Asia/Kolkata",
      data_realm: "live",
      rows: [
        {
          key: "sales:INR",
          kind: "sales",
          currency: "INR",
          now: v("100.00"),
          before: v("0.00"),
          change: { ...v(null, "percent", null), reason: "The period before was zero, so a change in percent cannot be given." },
          movement: "unknown",
          better: null,
        },
      ],
    } as Compared;
    const blocked = "No sale can be credited to a campaign this way: only 42.9% of orders came with a visit we can trace.";
    const campaigns = { data_realm: "live", model: "linear", lines: [], notes: [blocked, "Profit after ad spend is ..."] } as unknown as CampaignMoney;
    const partly = "Ad spend covers 30 of 90 days only: the other days have no ad spend readings, so this may count too little spend.";
    const summary: MoneySummary = {
      data_realm: "live",
      currencies: ["INR"],
      spend: [{ currency: "INR", confirmed_minor: 100, estimated_minor: 0, value: { notes: ["Other.", partly] } }],
      ai_cost: [{ currency: "USD", cost_minor: 12, calls: 3 }],
      cac_ai: { ...v("0.12", "currency", "USD"), classification: "calculated" },
      customers: { new: 1, returning: 0, orders_without_customer: 0 },
      roas: [],
    };
    const links = {
      payments: 1,
      received: { ...v("49900"), classification: "measured" },
      links: [{ name: "Link A", code: "MDX652V7", payments: 1, received: v("49900") }],
    };
    expect(spendCoverage(summary.spend)).toBe(partly);
    expect(spendCoverage([{ value: { notes: [] } }])).toBeNull();
    const lines = moneyCsv(compared, campaigns, "INR", summary, links).split("\r\n");
    // Both values there: the empty change cell says why.
    expect(lines[1]).toBe(
      "compared,Sales after refunds (INR),INR,100.00,0.00,,measured,\"Change: The period before was zero, so a change in percent cannot be given.\",real",
    );
    expect(lines).toContain(`by_campaign,,,,,,,,Shared equally,${blocked},real`);
    expect(lines).toContain(`spend_days,Days with ad spend readings,,,note,"${partly}",real`);
    expect(lines).toContain("ai_use,AI cost to win a new customer,USD,0.12,calculated,,real");
    expect(lines).toContain("payment_links,Received through links (already in sales),INR,499.00,1,measured,,real");
    expect(lines).toContain("payment_links,Link A (MDX652V7),INR,499.00,1,measured,,real");
    // No links section for sample numbers (none passed).
    expect(moneyCsv(compared, campaigns, "INR", summary).includes("payment_links")).toBe(false);
  });

  it("words a number that needs how sales are credited", () => {
    expect(plainReason("required context missing: attribution_model, attribution_window")).toBe("Choose how sales are credited.");
  });
});
