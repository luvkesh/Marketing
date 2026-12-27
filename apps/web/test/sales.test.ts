import { describe, expect, it } from "vitest";

import {
  customersPart,
  fullDaysLine,
  coverageLine,
  creditLine,
  importDetails,
  keyState,
  marginLine,
  modelOf,
  realmOf,
  revenueLine,
  sourceLabel,
  type Attribution,
  type IngestionKey,
  type Revenue,
} from "@/lib/sales";

const revenue = (over: Partial<Revenue> = {}): Revenue => ({
  currency: "INR",
  orders: 3,
  gross_minor: 1_349_900,
  refunded_minor: 100_000,
  net_minor: 1_249_900,
  margin_minor: null,
  orders_with_margin: 1,
  customers: 2,
  ...over,
});

const key = (over: Partial<IngestionKey> = {}): IngestionKey => ({
  id: "k",
  version: 1,
  status: "active",
  usable: true,
  usable_until: null,
  created_at: "2026-12-17T00:00:00Z",
  created_by: null,
  ...over,
});

describe("sales", () => {
  it("says net sales with their orders and refunds", () => {
    expect(revenueLine(revenue())).toBe("₹12,499.00 from 3 orders, ₹1,000.00 refunded");
    expect(revenueLine(revenue({ orders: 1, refunded_minor: 0, net_minor: 500 }))).toBe("₹5.00 from 1 order");
  });

  it("never shows an unknown margin as zero", () => {
    expect(marginLine(revenue())).toBe("Not given for every order (1 of 3 have one)");
    expect(marginLine(revenue({ orders_with_margin: 0 }))).toBe("Not given");
    expect(marginLine(revenue({ margin_minor: 0, orders_with_margin: 3 }))).toBe("₹0.00");
  });

  it("names a key's state", () => {
    const now = new Date("2026-12-17T10:00:00Z");
    expect(keyState(key(), now)).toBe("In use");
    expect(keyState(key({ status: "retired", usable_until: "2026-12-18T09:30:00Z" }), now)).toBe(
      "Replaced: still accepted for 24 more hours",
    );
    expect(keyState(key({ status: "retired", usable: false }), now)).toBe("Stopped");
  });

  it("reads the realm and the import's outcome", () => {
    expect(realmOf("demo")).toBe("demo");
    expect(realmOf(["live"])).toBe("live");
    expect(realmOf(undefined)).toBe("live");
    expect(
      importDetails({
        kind: "orders",
        rows: 3,
        created: 1,
        duplicate: 1,
        updated: 0,
        refunds_added: 0,
        invalid: [{ line: 4, reason: "value is empty" }],
        invalid_count: 2,
        ignored_columns: ["note"],
      }),
    ).toEqual([
      "1 added, 1 already here, 0 with new refunds.",
      "Columns not read: note.",
      "Line 4 skipped: value is empty.",
      "And 1 more rows skipped.",
    ]);
  });

  it("names the attribution models and falls back to the last visit", () => {
    expect(modelOf("linear")).toBe("linear");
    expect(modelOf(["first_touch"])).toBe("first_touch");
    expect(modelOf("platform")).toBe("last_touch");
    expect(modelOf(undefined)).toBe("last_touch");
  });

  it("says where credit went and how many orders could be traced", () => {
    expect(sourceLabel("google_ads")).toBe("Google Ads");
    expect(sourceLabel("newsletter_weekly")).toBe("Newsletter weekly");
    expect(sourceLabel(null)).toBe("No visit recorded");
    expect(creditLine({ key: "meta_ads", currency: "INR", credited_minor: 120_000, orders: 3 })).toBe(
      "₹1,200.00 credited, from 3 orders",
    );
    const a = { orders: 40, orders_with_touchpoints: 12, coverage_percent: "30.0" } as Attribution;
    expect(coverageLine(a)).toBe("12 of 40 orders (30%) have a visit we can trace.");
    expect(coverageLine({ ...a, orders: 0 })).toBe("No orders in this period.");
  });
});

describe("orderRef", () => {
  it("names a payment link's order by its link and payment, and keeps other ids", async () => {
    const { orderRef } = await import("../lib/sales");
    expect(orderRef("paylink:W9BYK64C:111122223338", "paylink")).toBe("Link W9BYK64C, payment 111122223338");
    // Recorded again after an undo: the stored suffix is ours, not the payment's (w1-2).
    expect(orderRef("paylink:QWKXG7T5:712345678902:2476511a2f45", "paylink")).toBe("Link QWKXG7T5, payment 712345678902");
    expect(orderRef("A-100", "api")).toBe("A-100");
  });
  it("names WhatsApp as people write it", async () => {
    const { sourceLabel } = await import("../lib/sales");
    expect(sourceLabel("whatsapp")).toBe("WhatsApp");
  });
});

describe("Sales totals wording (t5-4, t5-10)", () => {
  it("names the full days, the exclusive end being the day after the last", () => {
    expect(fullDaysLine("2026-11-21T18:30:00Z", "2026-12-21T18:30:00Z", "Asia/Kolkata")).toBe("22 Nov 2026 – 21 Dec 2026");
  });
  it("never shows no known customer as zero", () => {
    expect(customersPart(0)).toBe("customers not known (no order names one)");
    expect(customersPart(1)).toBe("1 customer");
    expect(customersPart(3)).toBe("3 customers");
  });
});

describe("Recent orders pages (tester-a #3, tester-e #5)", () => {
  it("says which orders are shown out of how many and pages through them", async () => {
    const { ordersPage, orderPageOf, orderOffset } = await import("../lib/sales");
    const all = Array.from({ length: 637 }, (_, i) => i);
    // The API sends one page of 50 at the offset asked for.
    const pageOf = (p: number) => all.slice(orderOffset(p, all.length), orderOffset(p, all.length) + 50);
    const first = ordersPage(pageOf(1), 1, all.length);
    expect(first.shown).toHaveLength(50);
    expect(first.line).toBe("Orders 1 to 50 of 637, newest first.");
    expect([first.newer, first.older]).toEqual([null, 2]);
    // Past the 500 the page used to read at most: every order can be reached.
    const end = ordersPage(pageOf(13), 13, all.length);
    expect(end.shown).toEqual(all.slice(600));
    expect(end.line).toBe("Orders 601 to 637 of 637, newest first.");
    expect([end.newer, end.older]).toEqual([12, null]);
    // A page past the end shows the last one.
    expect(orderOffset(99, all.length)).toBe(600);
    expect(ordersPage(pageOf(99), 99, all.length).line).toBe(end.line);
    expect(ordersPage(all.slice(0, 12), 1, 12)).toEqual({ shown: all.slice(0, 12), line: "", newer: null, older: null });
    expect([orderPageOf("3"), orderPageOf("x"), orderPageOf(["2"]), orderPageOf("99")]).toEqual([3, 1, 2, 99]);
  });
});
