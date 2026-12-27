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
  payPageMetadata,
  placementLabel,
  recordedMessage,
  rupeesToPaise,
  upiAmountWarning,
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

describe("recordedMessage", () => {
  const now = new Date("2026-12-22T16:30:00Z"); // 10 pm in India
  it("says a payment from today adds to the totals tomorrow", () => {
    expect(recordedMessage("2026-12-22T16:00:00Z", now)).toMatch(/recent orders now.*tomorrow/);
  });
  it("says an earlier payment shows now", () => {
    expect(recordedMessage("2026-12-21T10:00:00Z", now)).toBe("Counted. It now shows in Sales and on the Money page.");
  });
  it("goes by the India day, not the UTC one", () => {
    // 12:30 am on 23 Dec in India is still 22 Dec in UTC.
    expect(recordedMessage("2026-12-22T19:00:00Z", new Date("2026-12-22T19:05:00Z"))).toMatch(/tomorrow/);
  });
});

describe("upiAmountWarning", () => {
  it("warns above ₹1,00,000 only", () => {
    expect(upiAmountWarning(null)).toBeNull();
    expect(upiAmountWarning(10_000_000)).toBeNull();
    expect(upiAmountWarning(10_000_001)).toMatch(/₹1,00,000/);
  });
});

describe("the pay page's head", () => {
  it("names the business, never the product or the link's own name", () => {
    const meta = payPageMetadata({ brand: "Rao Yatra", payee_name: "Rao Yatra", active: true });
    expect(meta.title).toEqual({ absolute: "Pay Rao Yatra" });
    expect(meta.openGraph).toMatchObject({ title: "Pay Rao Yatra", images: [] });
    expect(meta.twitter).toMatchObject({ card: "summary", images: [] });
    expect(meta.appleWebApp).toEqual({ title: "Rao Yatra" });
    expect(meta.applicationName).toBeNull();
    expect(meta.keywords).toBeNull();
    expect(JSON.stringify(meta)).not.toMatch(/AutoGrow|siteName|"url"/);
    expect(meta.robots).toEqual({ index: false, follow: false });
    expect(meta.referrer).toBe("no-referrer");
    expect(payPageMetadata(null).title).toEqual({ absolute: "Pay by UPI" });
  });

  it("names the payee the page and the UPI app show, and does not say Pay for a closed link (t2-11)", () => {
    const open = payPageMetadata({ brand: "Sunrise Holidays", payee_name: "Sunrise Holidays Pvt Ltd", active: true });
    expect(open.title).toEqual({ absolute: "Pay Sunrise Holidays Pvt Ltd" });
    expect(open.description).toBe("Pay Sunrise Holidays Pvt Ltd by UPI.");
    const closed = payPageMetadata({ brand: "Sunrise Holidays", payee_name: "Sunrise Holidays Pvt Ltd", active: false });
    expect(closed.title).toEqual({ absolute: "Sunrise Holidays Pvt Ltd" });
    expect(String(closed.description)).toMatch(/closed/);
    expect(JSON.stringify(closed)).not.toMatch(/"Pay /);
  });
});
