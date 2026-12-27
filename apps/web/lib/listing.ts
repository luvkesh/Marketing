import type { Tone } from "@mos/ui";

import type { ArtName } from "./art";
import { datesText, dayText } from "./festivals";

export const DAYS = [
  "MONDAY",
  "TUESDAY",
  "WEDNESDAY",
  "THURSDAY",
  "FRIDAY",
  "SATURDAY",
  "SUNDAY",
] as const;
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

/** Opening to closing; a closing time before the opening time is on the next day. */
export function hoursSpan(open: string, close: string): string {
  return `${open} to ${close}${close && open && close < open ? " the next day" : ""}`;
}

/** The week as lines, Monday first: "Monday: 10:00 to 19:00" or "Sunday: closed". */
export function weekLines(content: Record<string, unknown>): string[] {
  const all = periods(content);
  return DAYS.map((d) => {
    const mine = all
      .filter((p) => p.day === d)
      .map((p) => hoursSpan(p.open, p.close));
    return `${dayName(d)}: ${mine.length ? mine.join(", ") : "closed"}`;
  });
}

/** The opening and closing time already set for a day, to fill the hours form. */
export function dayTimes(
  content: Record<string, unknown> | undefined,
  day: string,
): { open: string; close: string } {
  const first = content
    ? periods(content).find((p) => p.day === day)
    : undefined;
  return { open: first?.open ?? "", close: first?.close ?? "" };
}

/**
 * The week typed in the hours form: a day ticked Closed, or with neither time, is closed
 * (its hidden times are not used). Midnight as a closing time is the end of the day.
 */
export function weekPeriods(
  value: (name: string) => string,
): { periods: { day: Day; open: string; close: string }[] } | { error: string } {
  const periods: { day: Day; open: string; close: string }[] = [];
  for (const day of DAYS) {
    if (value(`closed_${day}`) === "on") continue;
    const open = value(`open_${day}`);
    const close = value(`close_${day}`);
    if (!open && !close) continue;
    if (!open || !close) {
      return { error: `Give both an opening and a closing time on ${dayName(day)}, or tick Closed.` };
    }
    periods.push({ day, open, close: close === "00:00" ? "24:00" : close });
  }
  if (!periods.length) return { error: "Give the hours of at least one day." };
  return { periods };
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
      const hours = c.closed ? "closed" : hoursSpan(str(c.open), str(c.close));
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
export function checkText(c: Check): {
  title: string;
  body: string;
  form: string;
} {
  const days =
    typeof c.facts.days_since === "number" ? c.facts.days_since : null;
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

export type TileKey = "offer" | "update" | "hours" | "special" | "photo";

/** The five things a person can do, each a tile with its picture and its form. */
export const TILES: readonly {
  key: TileKey;
  label: string;
  action: string;
  hint: string;
  art: ArtName;
}[] = [
  {
    key: "offer",
    label: "Offer",
    action: "Post an offer",
    hint: "A deal with a start and an end. Check the price and the dates: it is a promise.",
    art: "gift",
  },
  {
    key: "update",
    label: "Update",
    action: "Post an update",
    hint: "News in a few lines, with a button if you like.",
    art: "megaphone",
  },
  {
    key: "hours",
    label: "Opening hours",
    action: "Set opening hours",
    hint: "This replaces the whole week. Tick Closed on the days you are closed.",
    art: "alarm-clock",
  },
  {
    key: "special",
    label: "Special day",
    action: "Set a special day",
    hint: "A festival or holiday when your hours differ.",
    art: "party-popper",
  },
  {
    key: "photo",
    label: "Photo",
    action: "Add a photo",
    hint: "A recent picture from your Media library.",
    art: "images",
  },
];

interface Row {
  content: Record<string, unknown>;
  starts_on?: string | null;
  ends_on?: string | null;
  kind: string;
}

/** What a tile says under its name: what is set from here, in a few words. */
export function tileState(
  key: TileKey,
  u: {
    running_offers: Row[];
    last_post?: Row | null;
    hours?: Row | null;
    special_days: Row[];
    last_photo?: Row | null;
  },
): string {
  switch (key) {
    case "offer": {
      const o = u.running_offers[0];
      return o
        ? `${str(o.content.title)} until ${o.ends_on ? dayText(o.ends_on) : ""}`
        : "None running";
    }
    case "update":
      return u.last_post?.kind === "update"
        ? str(u.last_post.content.summary)
        : "Share some news";
    case "hours": {
      if (!u.hours) return "Not set from here";
      const open = weekLines(u.hours.content).filter(
        (l) => !l.endsWith("closed"),
      ).length;
      return `Open ${open} ${open === 1 ? "day" : "days"} a week`;
    }
    case "special": {
      const d = u.special_days[0];
      return d ? updateLine(d) : "None ahead";
    }
    case "photo":
      return u.last_photo
        ? `Last: ${photoCategory(str(u.last_photo.content.category)).toLowerCase()}`
        : "None yet";
  }
}

/** Why an offer's link is refused before it is sent, or null: Google takes only https:// links. */
export function offerLinkProblem(link: string): string | null {
  if (!link) return null;
  return HTTPS_LINK.test(link) ? null : "The link to use the offer must start with https://.";
}

/** A web address Google takes for a post's button or an offer's link. */
const HTTPS_LINK = /^https:\/\/[^\s/?#]+\.[^\s]+$/i;

/** Why an update's button link would be refused, or null when it is fine (or not needed). */
export function buttonLinkProblem(link: string): string | null {
  if (!link) return null;
  return HTTPS_LINK.test(link) ? null : "The button link must start with https://, such as https://example.com/book.";
}
