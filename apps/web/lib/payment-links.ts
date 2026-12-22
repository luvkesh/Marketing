import type { Schemas } from "@mos/api-client";

import { formatMinor, toMinor } from "./money";
import { minorToMajor } from "./metrics";

/** Tracked UPI payment links (backlog P.1.3). */
export type PaymentLink = Schemas["LinkOut"];
export type Payment = Schemas["PaymentOut"];
export type Placement = PaymentLink["placement"];

/** Who may name the UPI ID money goes to (`payments.manage`). */
export const PAYEE_ROLES: readonly string[] = ["owner"];
/** Who may make and archive links (`planning.write`). */
export const LINK_ROLES: readonly string[] = ["owner", "admin", "marketer"];
/** Who may record a payment or undo one (`data.manage`). */
export const RECORD_ROLES: readonly string[] = ["owner", "admin", "analyst"];

export const PLACEMENTS: readonly { key: Placement; label: string }[] = [
  { key: "whatsapp", label: "WhatsApp message" },
  { key: "instagram", label: "Instagram" },
  { key: "facebook", label: "Facebook" },
  { key: "email", label: "Email" },
  { key: "website", label: "Website" },
  { key: "poster", label: "Printed poster or flyer" },
  { key: "other", label: "Somewhere else" },
];

export const placementLabel = (key: string): string => PLACEMENTS.find((p) => p.key === key)?.label ?? key;

export function isPlacement(value: string): value is Placement {
  return PLACEMENTS.some((p) => p.key === value);
}

/** "₹499.00" for a fixed amount, or that the payer types it. */
export function amountLine(link: Pick<PaymentLink, "amount_minor" | "currency">): string {
  return link.amount_minor === null ? "Any amount (the payer types it)" : formatMinor(link.amount_minor, link.currency);
}

/** Rupees as typed ("499", "499.50") to paise; null when it is not an amount of ₹1 or more. */
export function rupeesToPaise(value: string): number | null {
  const minor = toMinor(value.replaceAll(",", "").trim(), "INR");
  return minor !== null && minor >= 100 ? minor : null;
}

/** What is wrong with an amount `rupeesToPaise` refused, in words: "499.999" has too many decimals. */
export function amountProblem(value: string): string {
  return /\.\d{3,}$/.test(value.replaceAll(",", "").trim())
    ? "Give rupees with at most 2 decimals (for example 499.50)."
    : "Give an amount of ₹1 or more (for example 499.50).";
}

/** True when an instant is after now: a payment cannot have been made in the future. */
export function isFuture(iso: string, now: Date = new Date()): boolean {
  return new Date(iso).getTime() > now.getTime();
}

/**
 * A date and time typed as India time (`2026-12-19T14:30`, from a datetime-local input) as
 * an instant; null when it is not one. UPI is India's, so its payment times are India time.
 */
export function indiaTimeToIso(local: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/.test(local)) return null;
  const date = new Date(`${local.length === 16 ? `${local}:00` : local}+05:30`);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** A bank reference number as we keep it: no spaces, upper case; null when it is not one. */
export function cleanReference(value: string): string | null {
  const text = value.replace(/\s+/g, "").toUpperCase();
  return /^[A-Z0-9]{6,40}$/.test(text) ? text : null;
}

export const indiaTime = (iso: string): string =>
  new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });

/** The signed token at the end of a link's page address; anything else is not one of ours. */
const TOKEN = /^[A-Za-z0-9_-]{64}$/;
export const isPayToken = (value: string): boolean => TOKEN.test(value);

/** The API counts money in paise; the figure on screen is in rupees. */
export function moneyValue(minor: string | null | undefined, currency: string | null | undefined): string | null {
  return minor === null || minor === undefined ? null : minorToMajor(minor, currency ?? "INR");
}

/** What happened to the last message from Razorpay, in plain words. */
export const RAZORPAY_OUTCOMES: Record<Schemas["ProviderEventOut"]["outcome"], string> = {
  counted: "a payment was counted",
  already_counted: "that payment was already counted",
  unmatched: "a payment on a QR code that no link here has",
  ignored: "nothing to count",
  refused: "it could not be read",
};
