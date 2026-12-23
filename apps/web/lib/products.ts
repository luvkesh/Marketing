/**
 * Reading the Products page's price fields. Each way an amount can be wrong gets its own
 * reason, so a person is not told about decimals when the number is too large or not a
 * number at all.
 */
import { toMinor } from "./money";

// The API's ceiling for an amount in minor units (bi_schemas.MAX_PRICE_MINOR).
const MAX_MINOR = 10 ** 17;

/** A price field as minor units (null when empty), or why it cannot be one, in plain words. */
export function readAmount(raw: string, currency: string, what: string): { minor: number | null } | { error: string } {
  const typed = raw.trim();
  if (!typed) return { minor: null };
  const cleaned = typed.replaceAll(",", "");
  if (!/^-?\d+(\.\d+)?$/.test(cleaned)) return { error: `${what} is not a number. Write it like 1299.50.` };
  if (cleaned.startsWith("-")) return { error: `${what} cannot be below zero.` };
  const [whole = ""] = cleaned.split(".");
  if (whole.replace(/^0+/, "").length > 15) return { error: `${what} is too large.` };
  const minor = toMinor(typed, currency);
  // Too large to hold exactly (above about 9 million million in minor units) is not a
  // decimals problem: the whole part alone does not fit either.
  if (minor === null && toMinor(whole, currency) === null) return { error: `${what} is too large.` };
  if (minor === null) {
    return typed.includes(",")
      ? { error: `${what} has its commas in the wrong places. Write it like 1299.50.` }
      : { error: `${what} has more decimals than ${currency} allows.` };
  }
  if (minor > MAX_MINOR) return { error: `${what} is too large.` };
  return { minor };
}

/** Why a profit figure is not available, in the page's own words ("Your cost" column). */
const MARGIN_REASON: Record<string, string> = {
  "price missing": "price not set",
  "unit cost missing": "your cost not set",
  "price is zero": "the price is zero",
};

export const marginReason = (reason: string): string => MARGIN_REASON[reason] ?? reason;

/** The Add product form's own checks, in its words, before the API's. Null when fine. */
export function productProblem(fields: { sku: string; name: string; currency: string }): string | null {
  if (!fields.sku) return "Write a product code (SKU), such as DEL-GOA.";
  if (!fields.name) return "Write the product's name.";
  if (!/^[A-Z]{3}$/.test(fields.currency)) return "Use a three-letter currency code such as INR.";
  return null;
}

/** One of the API's reasons for a product, as the form names things. */
export function productReason(reason: string): string {
  if (/not a currency code/i.test(reason)) return "Use a three-letter currency code such as INR.";
  return reason.replace(/^Sku\b/, "Product code (SKU)").replace(/\bunit cost\b/gi, "your cost");
}
