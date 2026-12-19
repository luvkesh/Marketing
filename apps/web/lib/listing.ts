import type { Tone } from "@mos/ui";

import { datesText, dayText } from "./festivals";

/** Who may change the Google listing: the people who publish. */
export const LISTING_ROLES: readonly string[] = ["owner", "admin", "marketer"];

export const DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"] as const;
export type Day = (typeof DAYS)[number];

export const BUTTONS: readonly { value: string; label: string }[] = [
  { value: "", label: "No button" },
  { value: "BOOK", label: "Book" },
  { value: "ORDER", label: "Order online" },
  { value: "SHOP", label: "Buy" },
  { value: "LEARN_MORE", label: "Learn more" },
  { value: "SIGN_UP", label: "Sign up" },
  { value: "CALL", label: "Call now" },
];

/** Google's photo categories, in plain words. */
export const PHOTO_CATEGORIES: readonly { value: string; label: string }[] = [
  { value: "ADDITIONAL", label: "General" },
  { value: "EXTERIOR", label: "Outside" },
  { value: "INTERIOR", label: "Inside" },
  { value: "PRODUCT", label: "Product" },
  { value: "AT_WORK", label: "At work" },
  { value: "TEAMS", label: "Team" },
  { value: "FOOD_AND_DRINK", label: "Food and drink" },
  { value: "MENU", label: "Menu" },
  { value: "ROOMS", label: "Rooms" },
  { value: "COMMON_AREA", label: "Common area" },
  { value: "COVER", label: "Cover photo" },
  { value: "PROFILE", label: "Profile photo" },
];

const KIND: Readonly<Record<string, string>> = {
  offer: "Offer",
  update: "Update",
  hours: "Opening hours",
  special_hours: "Special day",
  photo: "Photo",
};

const STATUS: Readonly<Record<string, { label: string; tone: Tone }>> = {
  queued: { label: "Queued", tone: "neutral" },
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  live: { label: "Live on Google", tone: "success" },
  unknown: { label: "Checking", tone: "warning" },
  failed: { label: "Not done", tone: "danger" },
};

export function kindLabel(kind: string): string {
  return KIND[kind] ?? kind;
}

export function listingStatus(status: string): { label: string; tone: Tone } {
  return STATUS[status] ?? { label: status, tone: "neutral" };
}

export function dayName(day: string): string {
  return day.charAt(0) + day.slice(1).toLowerCase();
}

export function photoCategory(value: string): string {
  return PHOTO_CATEGORIES.find((c) => c.value === value)?.label ?? value;
}

interface Period {
  day: string;
  open: string;
  close: string;
}

function periods(content: Record<string, unknown>): Period[] {
  const raw = content.periods;
  return Array.isArray(raw) ? (raw as Period[]) : [];
}

/** The week as lines, Monday first: "Monday: 10:00 to 19:00" or "Sunday: closed". */
export function weekLines(content: Record<string, unknown>): string[] {
  const all = periods(content);
  return DAYS.map((d) => {
    const mine = all.filter((p) => p.day === d).map((p) => `${p.open} to ${p.close}`);
    return `${dayName(d)}: ${mine.length ? mine.join(", ") : "closed"}`;
  });
}

/** The opening and closing time already set for a day, to fill the hours form. */
export function dayTimes(content: Record<string, unknown> | undefined, day: string): { open: string; close: string } {
  const first = content ? periods(content).find((p) => p.day === day) : undefined;
  return { open: first?.open ?? "", close: first?.close ?? "" };
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** One line that says what a change is, for lists. */
export function updateLine(u: {
  kind: string;
  content: Record<string, unknown>;
  starts_on?: string | null;
  ends_on?: string | null;
}): string {
  const c = u.content;
  switch (u.kind) {
    case "offer":
      return `${str(c.title)} (${u.starts_on && u.ends_on ? datesText(u.starts_on, u.ends_on) : "no dates"})`;
    case "update":
      return str(c.summary);
    case "hours":
      return weekLines(c)
        .filter((l) => !l.endsWith("closed"))
        .join("; ");
    case "special_hours": {
      const day = u.starts_on ? dayText(u.starts_on) : "";
      const name = str(c.name);
      const hours = c.closed ? "closed" : `${str(c.open)} to ${str(c.close)}`;
      return `${name ? `${name}, ` : ""}${day}: ${hours}`;
    }
    case "photo":
      return `${photoCategory(str(c.category))} photo`;
    default:
      return u.kind;
  }
}

export interface Check {
  key: string;
  fix: string;
  facts: Record<string, unknown>;
}

/** What a check asks for, in plain words, and the form that settles it. */
export function checkText(c: Check): { title: string; body: string; form: string } {
  const days = typeof c.facts.days_since === "number" ? c.facts.days_since : null;
  switch (c.key) {
    case "nothing_posted":
      return {
        title: "Nothing new on your listing",
        body:
          days === null
            ? "No offer or update has been posted from here yet. A fresh post gives people a reason to choose you."
            : `Your last post was ${days} days ago and no offer is running. Post an offer or an update.`,
        form: "offer",
      };
    case "offer_ending":
      return {
        title: "An offer is about to end",
        body: `"${str(c.facts.title)}" ends on ${dayText(str(c.facts.ends_on))}. Post the next one so your listing does not go quiet.`,
        form: "offer",
      };
    case "special_day":
      return {
        title: `${str(c.facts.name)} is coming`,
        body: `Say whether you are open on ${dayText(str(c.facts.day))}, so nobody arrives to a closed door.`,
        form: "special",
      };
    case "no_new_photo":
      return {
        title: "Time for a new photo",
        body:
          days === null
            ? "No photo has been added from here yet. Add one from your Media library."
            : `Your last photo went up ${days} days ago. Add a recent one from your Media library.`,
        form: "photo",
      };
    default:
      return { title: c.key, body: "", form: "" };
  }
}
