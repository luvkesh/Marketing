import type { Schemas } from "@mos/api-client";
import type { Metadata } from "next";

import { formatMinor, toMinor } from "./money";
import { minorToMajor } from "./metrics";

/** Tracked UPI payment links (backlog P.1.3). */
export type PaymentLink = Schemas["LinkOut"];
export type Payment = Schemas["PaymentOut"];
export type Placement = PaymentLink["placement"];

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

/**
 * Rupees as typed ("499", "499.50", "1,00,000") to paise; null when it is not an amount of ₹1
 * or more. Commas are only digit grouping (the shared money parser checks it): "499,50" is a
 * typo for 499.50 or 49,950, so it is refused, never read as either.
 */
export function rupeesToPaise(value: string): number | null {
  const minor = toMinor(value.trim(), "INR");
  return minor !== null && minor >= 100 ? minor : null;
}

/**
 * Why a typed amount was refused, in words; null when it is fine. "499,50" (a comma where
 * the dot goes) says how to write it; "499.999" has too many decimals.
 */
export function amountProblem(value: string, what = "Give an amount of ₹1 or more."): string | null {
  if (rupeesToPaise(value) !== null) return null;
  if (/^\s*\d+,\d{1,2}\s*$/.test(value)) {
    return `Write rupees with a dot before the paise, for example ${value.trim().replace(",", ".")}.`;
  }
  if (/\.\d{3,}$/.test(value.replaceAll(",", "").trim())) return "Give rupees with at most 2 decimals (for example 499.50).";
  return what;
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

/** The India-time day of an instant, "2026-12-22". */
const indiaDay = (date: Date): string => date.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

/**
 * What a recorded payment now changes. Sales' and Money's totals count full days up to
 * yesterday, so a payment from today is in Sales' recent orders now and in the totals
 * tomorrow (t5-4).
 */
export function recordedMessage(paidAtIso: string, now: Date = new Date()): string {
  return indiaDay(new Date(paidAtIso)) === indiaDay(now)
    ? "Counted. It is in Sales' recent orders now. Sales and Money total full days up to yesterday, so it adds to their totals tomorrow."
    : "Counted. It now shows in Sales and on the Money page.";
}

/**
 * NPCI's usual cap on one UPI payment is ₹1,00,000 (higher only for some kinds of business),
 * so a larger fixed amount may not be payable in one go (t5-11). A warning, not a limit:
 * the payer's bank decides.
 */
export const UPI_USUAL_LIMIT_MINOR = 10_000_000;

export function upiAmountWarning(amountMinor: number | null): string | null {
  return amountMinor !== null && amountMinor > UPI_USUAL_LIMIT_MINOR
    ? "Most UPI apps take at most ₹1,00,000 in one payment (only some kinds of business can take more), so payers may not be able to pay this amount in one go."
    : null;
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

/**
 * The head of a payment link's public page: the business's name, never the product's (the
 * root layout's title, share pictures, app name and keywords would advertise us in every
 * WhatsApp preview), and never the link's own name, which only the team sees.
 */
export function payPageMetadata(found: Pick<Schemas["PublicLinkOut"], "brand" | "payee_name" | "active"> | null): Metadata {
  // The page and the payer's UPI app name the payee, so the tab and the preview do too; a
  // closed link does not invite anyone to pay.
  const title = !found ? "Pay by UPI" : found.active ? `Pay ${found.payee_name}` : found.payee_name;
  const description = !found
    ? "This payment link does not work."
    : found.active
      ? `Pay ${found.payee_name} by UPI.`
      : `This payment link is closed. Ask ${found.payee_name} for a new one.`;
  return {
    title: { absolute: title },
    description,
    applicationName: null,
    keywords: null,
    category: null,
    robots: { index: false, follow: false },
    referrer: "no-referrer",
    // No url, site name or images: they would name the product or show its share picture.
    openGraph: { type: "website", title, description, images: [] },
    twitter: { card: "summary", title, description, images: [] },
    appleWebApp: { title: found?.brand ?? "Pay by UPI" },
  };
}
