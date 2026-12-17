import { describe, expect, it } from "vitest";

import { importDetails, keyState, marginLine, realmOf, revenueLine, type IngestionKey, type Revenue } from "@/lib/sales";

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
});
