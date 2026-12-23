import { describe, expect, it } from "vitest";

import { HI_PAGES } from "@/lib/i18n/nav";
import { NAV } from "@/lib/nav";
import {
  PLACEMENTS,
  amountLine,
  amountProblem,
  cleanReference,
  indiaTimeToIso,
  isFuture,
  isPayToken,
  isPlacement,
  moneyValue,
  placementLabel,
  rupeesToPaise,
} from "@/lib/payment-links";
import { PRIVATE_PATHS } from "@/lib/site";

describe("payment links", () => {
  it("shows paise from the API as rupees, and keeps a missing figure missing", () => {
    expect(moneyValue("49900", "INR")).toBe("499.00");
    expect(moneyValue("0", "INR")).toBe("0.00");
    expect(moneyValue(null, "INR")).toBeNull();
  });

  it("is in Results & money, with a Hindi label", () => {
    expect(NAV.find((n) => n.segment === "payment-links")?.group).toBe("results");
    expect(HI_PAGES["payment-links"]).toBeTruthy();
  });

  it("keeps pay pages out of search engines", () => {
    expect(PRIVATE_PATHS).toContain("/pay/");
  });

  it("turns rupees as typed into paise, and refuses less than one rupee", () => {
    expect(rupeesToPaise("499")).toBe(49_900);
    expect(rupeesToPaise("1,499.50")).toBe(149_950);
    expect(rupeesToPaise("0.50")).toBeNull();
    expect(rupeesToPaise("abc")).toBeNull();
    expect(rupeesToPaise("")).toBeNull();
  });

  it("says what is wrong with a refused amount", () => {
    expect(amountProblem("499.999")).toBe("Give rupees with at most 2 decimals (for example 499.50).");
    expect(amountProblem("1,000.555")).toMatch(/at most 2 decimals/);
    expect(amountProblem("0.50")).toBe("Give an amount of ₹1 or more.");
    expect(amountProblem("abc")).toMatch(/₹1 or more/);
  });

  it("knows a payment time in the future", () => {
    const now = new Date("2026-12-22T10:00:00Z");
    expect(isFuture("2027-01-10T04:30:00.000Z", now)).toBe(true);
    expect(isFuture("2026-12-22T09:59:00.000Z", now)).toBe(false);
  });

  it("never reads a comma as a decimal mark, and says how to write it", () => {
    // "499,50" was saved as ₹49,950: a comma is only digit grouping.
    expect(rupeesToPaise("499,50")).toBeNull();
    expect(rupeesToPaise("1,5")).toBeNull();
    expect(rupeesToPaise("1,00,000")).toBe(10_000_000);
    expect(rupeesToPaise("100,000")).toBe(10_000_000);
    expect(amountProblem("499,50")).toMatch(/499\.50/);
    expect(amountProblem("abc")).toBe("Give an amount of ₹1 or more.");
    expect(amountProblem("499")).toBeNull();
  });

  it("reads a typed date and time as India time", () => {
    expect(indiaTimeToIso("2026-12-19T14:30")).toBe("2026-12-19T09:00:00.000Z");
    expect(indiaTimeToIso("2026-12-19T00:15:30")).toBe("2026-12-18T18:45:30.000Z");
    expect(indiaTimeToIso("19/12/2026 14:30")).toBeNull();
    expect(indiaTimeToIso("")).toBeNull();
  });

  it("cleans a bank reference number", () => {
    expect(cleanReference(" 4123 4567 8901 ")).toBe("412345678901");
    expect(cleanReference("axis-123")).toBeNull();
    expect(cleanReference("123")).toBeNull();
  });

  it("names placements and amounts in plain words", () => {
    expect(PLACEMENTS.map((p) => p.key)).toContain("poster");
    expect(isPlacement("poster")).toBe(true);
    expect(isPlacement("billboard")).toBe(false);
    expect(placementLabel("whatsapp")).toBe("WhatsApp message");
    expect(amountLine({ amount_minor: 49_900, currency: "INR" })).toBe("₹499.00");
    expect(amountLine({ amount_minor: null, currency: "INR" })).toMatch(/Any amount/);
  });

  it("knows the shape of a page token", () => {
    expect(isPayToken("A".repeat(64))).toBe(true);
    expect(isPayToken("A".repeat(63))).toBe(false);
    expect(isPayToken(`${"A".repeat(63)}/`)).toBe(false);
  });
});
