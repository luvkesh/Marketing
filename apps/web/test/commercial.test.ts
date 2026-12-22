import { describe, expect, it } from "vitest";

import {
  aiLine,
  customersLine,
  labels,
  modelName,
  provenance,
  spendSplit,
  symbolOf,
  windowLine,
  windowOf,
  type Commercial,
  type Value,
} from "@/lib/commercial";
import { glossaryEntry } from "@/lib/glossary";
import { NAV } from "@/lib/nav";

const value = (over: Partial<Value> = {}): Value => ({
  status: "ok",
  value: "2.25",
  unit: "ratio",
  classification: "calculated",
  context: {
    window: "2026-12-06..2026-12-12 (Asia/Kolkata)",
    model: "last_touch",
    attribution_model: "last_touch",
    attribution_window: "30 days before each order",
  },
  period: ["2026-12-06", "2026-12-12"],
  ...over,
});

const summary = (currencies: string[]): Commercial =>
  ({
    days: 7,
    first_day: "2026-12-06",
    last_day: "2026-12-12",
    time_zone: "Asia/Kolkata",
    currencies,
  }) as Commercial;

describe("money", () => {
  it("names every number's model and window", () => {
    expect(provenance(value())).toBe("Last visit · visits up to 30 days before each order · 6 Dec 2026 – 12 Dec 2026");
    expect(provenance(value({ context: { model: "none (all first-party sales)" } }))).toBe(
      "All your own sales · 6 Dec 2026 – 12 Dec 2026",
    );
    expect(modelName("first_touch")).toBe("First visit");
    expect(modelName("linear")).toBe("Shared equally");
    expect(modelName(undefined)).toBe("Not named");
  });

  it("uses plain labels in the window's currency, with the platform term on hover", () => {
    expect(labels(summary(["INR"])).roas).toBe("Sales for every ₹1 spent on ads");
    expect(labels(summary(["INR"])).mer).toBe("Sales for every ₹1 of all marketing");
    expect(labels(summary(["USD"])).roas).toBe("Sales for every $1 spent on ads");
    expect(labels(summary([])).cac).toBe("Cost to win a new customer");
    // No spend or sales yet: the organization's own currency, not rupees for everyone.
    expect(labels(summary([]), "USD").roas).toBe("Sales for every $1 spent on ads");
    expect(labels(summary(["INR", "USD"]), "AED").mer).toBe("Sales for every AED1 of all marketing");
    expect(labels(summary([])).contribution).toBe("Left after costs");
    expect(symbolOf("INR")).toBe("₹");
    expect(glossaryEntry("roas")?.term).toBe("ROAS (return on ad spend)");
    expect(glossaryEntry("mer")?.term).toBe("MER (marketing efficiency ratio)");
    expect(glossaryEntry("cac")?.term).toBe("CAC (customer acquisition cost)");
    expect(glossaryEntry("contribution_after_ad_spend")?.plain).toBe("Left after costs");
  });

  it("reads the window and says what the spend and customers are", () => {
    expect(windowOf("7")).toBe(7);
    expect(windowOf(["90"])).toBe(90);
    expect(windowOf("14")).toBe(30);
    expect(windowOf(undefined)).toBe(30);
    expect(windowLine(summary(["INR"]))).toBe("6 Dec 2026 – 12 Dec 2026 (Asia/Kolkata)");
    const line = { currency: "INR", value: value(), by_channel: [] };
    expect(spendSplit({ ...line, confirmed_minor: 30_000, estimated_minor: 10_000 })).toBe(
      "₹300.00 confirmed, ₹100.00 still an estimate",
    );
    expect(spendSplit({ ...line, confirmed_minor: 30_000, estimated_minor: 0 })).toBe("₹300.00 confirmed");
    expect(customersLine({ new: 1, returning: 3, orders_without_customer: 0 })).toBe("1 new, 3 returning");
    expect(customersLine({ new: 0, returning: 0, orders_without_customer: 2 })).toBe("0 new, 0 returning; 2 orders name no customer");
    expect(customersLine({ new: 1, returning: 0, orders_without_customer: 1 })).toBe("1 new, 0 returning; 1 order names no customer");
    expect(customersLine({ new: 0, returning: 0, orders_without_customer: 0 })).toBe("not known, no orders in these days");
  });

  it("says what the brand's AI use cost, beside the ads, in plain words", () => {
    expect(aiLine({ currency: "USD", cost_minor: 250, calls: 2 })).toBe("$2.50 for 2 AI requests");
    expect(aiLine({ currency: "USD", cost_minor: 1, calls: 1 })).toBe("$0.01 for 1 AI request");
    expect(labels(summary(["INR"])).ai).toBe("AI use");
    expect(labels(summary(["INR"])).cacAi).toBe("AI cost to win a new customer");
  });

  it("is in Results & money", () => {
    expect(NAV.find((n) => n.segment === "money")?.group).toBe("results");
  });
});
