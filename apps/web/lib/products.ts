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
  if (minor === null) {
    return typed.includes(",")
      ? { error: `${what} has its commas in the wrong places. Write it like 1299.50.` }
      : { error: `${what} has more decimals than ${currency} allows.` };
  }
  if (minor > MAX_MINOR) return { error: `${what} is too large.` };
  return { minor };
}
