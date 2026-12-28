import type { Schemas } from "@mos/api-client";
import type { Metadata } from "next";

/** Tracked links and the brand's link page (backlog P.1.5). */
export type TrackedLink = Schemas["TrackedLinkOut"];

export const MAX_ON_LINK_PAGE = 12;

/**
 * A web address as typed, made ready for the API: "example.com/offer" becomes
 * "https://example.com/offer". Null when it cannot be a public HTTPS page: the API checks
 * again and has the last word.
 */
export function cleanAddress(value: string): string | null {
  const typed = value.trim();
  if (typed === "" || /\s/.test(typed)) return null;
  const withScheme = /^[a-z][a-z0-9+.-]*:/i.test(typed) ? typed : `https://${typed}`;
  let url: URL;
  try {
    url = new URL(withScheme);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username !== "" || url.password !== "") return null;
  if (!url.hostname.includes(".") || (url.port !== "" && url.port !== "443")) return null;
  return url.toString();
}

/**
 * The code a person sees for a link: the one in its short address (".../l/J5UBUCU9"), so
 * reading it out or typing it opens the link. Null when the address has no short code.
 */
export function shareCode(goUrl: string): string | null {
  const match = /\/l\/([A-Za-z0-9]{8})\/?$/.exec(goUrl);
  return match?.[1] ?? null;
}

/** One punycode label ("p1b6ci4b4b3a") back to Unicode (RFC 3492 decoding). Null if malformed. */
function punyDecode(input: string): string | null {
  const base = 36;
  const out: number[] = [];
  const cut = input.lastIndexOf("-");
  for (let j = 0; j < Math.max(cut, 0); j++) {
    const code = input.charCodeAt(j);
    if (code >= 0x80) return null;
    out.push(code);
  }
  let n = 128;
  let bias = 72;
  let i = 0;
  for (let at = cut > 0 ? cut + 1 : 0; at < input.length; ) {
    const old = i;
    for (let w = 1, k = base; ; k += base) {
      if (at >= input.length) return null;
      const c = input.charCodeAt(at++);
      const digit = c - 48 < 10 ? c - 22 : c - 65 < 26 ? c - 65 : c - 97 < 26 ? c - 97 : base;
      if (digit >= base) return null;
      i += digit * w;
      const t = k <= bias ? 1 : k >= bias + 26 ? 26 : k - bias;
      if (digit < t) break;
      w *= base - t;
      if (i > 0x10ffff * 4) return null;
    }
    const length = out.length + 1;
    let delta = old === 0 ? Math.floor((i - old) / 700) : Math.floor((i - old) / 2);
    delta += Math.floor(delta / length);
    let k = 0;
    for (; delta > 455; k += base) delta = Math.floor(delta / 35);
    bias = Math.floor(k + (36 * delta) / (delta + 38));
    n += Math.floor(i / length);
    i %= length;
    if (n > 0x10ffff) return null;
    out.splice(i++, 0, n);
  }
  return String.fromCodePoint(...out);
}

/** A host as people write it: "xn--h2brj9c" labels shown in their own script. */
function readableHost(host: string): string {
  return host
    .split(".")
    .map((label) => (label.toLowerCase().startsWith("xn--") ? (punyDecode(label.slice(4)) ?? label) : label))
    .join(".");
}

/**
 * The address without "https://" and without the values we add, for a list row. Shown as
 * the person wrote it: a host in another script is not punycode, and the path is not
 * percent-encoded ("उदाहरण.भारत/दिवाली"). Only for reading; the link itself is unchanged.
 */
export function shortAddress(value: string): string {
  try {
    const url = new URL(value);
    const path = url.pathname === "/" ? "" : url.pathname;
    let shownPath = path;
    try {
      shownPath = decodeURI(path);
    } catch {
      // A malformed escape: show the path as it is.
    }
    return `${readableHost(url.hostname)}${shownPath}`;
  } catch {
    return value;
  }
}

/**
 * The link page's own metadata: the business's name and its links, never the product's.
 * Every field the root layout sets for the product (description, Open Graph, Twitter card,
 * share image, app name) is replaced, so a shared bio link previews the business alone.
 * Not indexed: the address carries a token.
 */
export function linkPageMetadata(found: Pick<Schemas["PublicBioOut"], "brand" | "links"> | null): Metadata {
  const title = found ? `${found.brand}: links` : "Links";
  const names = found?.links.map((l) => l.name) ?? [];
  const description = !found
    ? "This link page does not work."
    : names.length
      ? `${found.brand}: ${names.slice(0, 5).join(" · ")}${names.length > 5 ? " and more" : ""}`
      : `Links from ${found.brand}.`;
  return {
    title: { absolute: title },
    description,
    applicationName: null,
    keywords: null,
    category: null,
    robots: { index: false, follow: false },
    // No url, site name or images: they would name the product or show its share picture.
    openGraph: { type: "website", title, description, images: [] },
    twitter: { card: "summary", title, description, images: [] },
    appleWebApp: { title: found?.brand ?? "Links" },
  };
}

/**
 * Apps that open a shared link only to draw its preview (WhatsApp, Facebook and Instagram,
 * X, LinkedIn, Telegram, Slack, Discord, Skype, iMessage, Pinterest), by their published
 * user agents. Not a person, so not a click.
 */
const PREVIEW_BOTS =
  /whatsapp|facebookexternalhit|facebot|meta-externalagent|twitterbot|linkedinbot|telegrambot|slackbot|discordbot|skypeuripreview|applebot|pinterest(bot)?\/|redditbot|embedly|bingpreview/i;

/**
 * Search crawlers and other robots (they name themselves "compatible; …bot" or "…spider"),
 * and programs rather than browsers (curl, wget, script libraries, headless browsers). A
 * browser always sends a user agent, so a request with none is not a person either.
 */
const ROBOTS =
  /compatible;[^)]*(bot|crawler|spider)|googlebot|bingbot|duckduckbot|baiduspider|yandex(bot)?\/|bytespider|petalbot|ahrefsbot|semrushbot|gptbot|claudebot|ccbot|amazonbot|crawler|spider|^curl\/|^wget\/|python-requests|python-urllib|python-httpx|aiohttp|go-http-client|okhttp|^java\/|libwww-perl|apache-httpclient|node-fetch|undici|axios\/|headlesschrome|phantomjs/i;

/**
 * Whether a request to a link's address is not a person's click: a HEAD request, a preview
 * bot, a crawler or script, or a request with no user agent.
 */
export function notAClick(method: string, userAgent: string | null): boolean {
  const agent = (userAgent ?? "").trim();
  return method.toUpperCase() === "HEAD" || agent === "" || PREVIEW_BOTS.test(agent) || ROBOTS.test(agent);
}

type PlannedPost = { id: string; topic: string; channel: string; status: string; planned_at: string; timezone: string };

/** Days around today whose planned posts a new link can be made for. */
const POSTS_BEFORE = 30;
const POSTS_AFTER = 60;
/** Most posts offered in the list (the nearest to today). */
const POSTS_SHOWN = 100;

function addDays(day: string, n: number): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/**
 * The planned posts a tracked link can be made for (its sales then show as that post's on
 * The Daily Grow): from a month before today to two months after, not cancelled, nearest
 * to today first, each with its own day.
 */
export const postChoices = {
  from: (today: string) => addDays(today, -POSTS_BEFORE),
  to: (today: string) => addDays(today, POSTS_AFTER),
  list<T extends PlannedPost>(entries: readonly T[], now: Date = new Date()): (T & { day: string })[] {
    return entries
      .filter((e) => e.status !== "cancelled")
      .map((e) => ({
        ...e,
        day: new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: e.timezone }).format(new Date(e.planned_at)),
      }))
      .sort((a, b) => Math.abs(Date.parse(a.planned_at) - now.getTime()) - Math.abs(Date.parse(b.planned_at) - now.getTime()))
      .slice(0, POSTS_SHOWN);
  },
};
