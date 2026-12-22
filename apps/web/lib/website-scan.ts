/**
 * What a scan of the business's own website found (backlog 1.4.7), as the setup step and
 * Home show it. The scan itself is code on the server: name, tagline, colours, fonts,
 * logos, photos, products and social pages, each with the page it came from. Nothing is
 * kept until a person ticks it.
 */
import type { Schemas } from "@mos/api-client";

import { formatMinor } from "./money";

export type BrandScan = Schemas["BrandScanOut"];
export type SiteRead = Schemas["ResearchSiteReadOut"];
export type ScanState = "none" | "reading" | "ready" | "failed" | "unreadable";

/**
 * Where the scan stands: no website read yet; the site is being read (or read and waiting
 * for the scan); a scan to look at; the read failed; or the scan found no readable page.
 */
export function scanState(read: SiteRead | null, scan: BrandScan | null): ScanState {
  if (read && (read.status === "requested" || read.status === "reading")) return "reading";
  if (read && read.status === "failed") return "failed";
  if (read && read.status === "read" && (!scan || scan.site_read_id !== read.id)) return "reading";
  if (!scan) return "none";
  return scan.status === "failed" ? "unreadable" : "ready";
}

/** How far the read is, in words: "Read 12 of 30 pages". */
export function readProgress(read: SiteRead): string {
  const p = read.pages;
  const done = p.captured + p.refused + p.failed;
  const total = done + p.requested;
  return total ? `Read ${done} of ${total} ${total === 1 ? "page" : "pages"}` : "Looking for your pages";
}

/** Why a read failed, in plain words. */
export function readFailure(reason: string | null): string {
  switch (reason) {
    case "robots_txt":
      return "Your website's robots.txt file asks robots not to read it, so we didn't.";
    case "unknown_host":
    case "dns":
      return "We couldn't find a website at that address.";
    default:
      return "We couldn't read your website just now. Try again in a few minutes.";
  }
}

export const LOGO_KIND: Record<BrandScan["found"]["logos"][number]["kind"], string> = {
  jsonld: "Named as your logo",
  img: "Logo on your pages",
  touch_icon: "App icon",
  icon: "Browser tab icon",
};

export const SOCIAL_LABEL: Record<string, string> = {
  instagram: "Instagram",
  facebook: "Facebook",
  linkedin: "LinkedIn",
  youtube: "YouTube",
  x: "X (Twitter)",
  tiktok: "TikTok",
  pinterest: "Pinterest",
  threads: "Threads",
  whatsapp: "WhatsApp",
  app_store: "App Store",
  google_play: "Google Play",
};

export function priceShown(p: { price_minor: number | null; currency: string | null }): string {
  return p.price_minor !== null && p.currency ? formatMinor(p.price_minor, p.currency) : "No price shown";
}

/** The page's address without "https://" and the site's own host, for short labels. */
export function pageLabel(url: string, domain: string): string {
  try {
    const u = new URL(url);
    const host = u.hostname.replace(/^www\./, "");
    const path = u.pathname === "/" ? "home page" : u.pathname;
    return host === domain ? path : `${host}${u.pathname}`;
  } catch {
    return url;
  }
}

/** The lines "what changed since last time" lists; empty when nothing did. */
export function changeLines(changes: BrandScan["changes"]): string[] {
  if (!changes) return [];
  const lines: string[] = [];
  const text = (label: string, c: { before: string | null; after: string | null } | null | undefined) => {
    if (!c) return;
    if (c.after && c.before) lines.push(`${label} changed from “${c.before}” to “${c.after}”.`);
    else if (c.after) lines.push(`${label} is now “${c.after}”.`);
    else lines.push(`${label} is no longer shown.`);
  };
  text("Your name", changes.name);
  text("Your tagline", changes.tagline);
  text("Your description", changes.description);
  const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
  const pair = (added: number, removed: number, one: string, many: string) => {
    if (added) lines.push(`${count(added, `new ${one}`, `new ${many}`)}.`);
    if (removed) lines.push(`${count(removed, one, many)} no longer on the site.`);
  };
  pair(changes.colors_added?.length ?? 0, changes.colors_removed?.length ?? 0, "colour", "colours");
  pair(changes.fonts_added?.length ?? 0, changes.fonts_removed?.length ?? 0, "font", "fonts");
  pair(changes.logos_added?.length ?? 0, changes.logos_removed?.length ?? 0, "logo", "logos");
  pair(changes.images_added?.length ?? 0, changes.images_removed?.length ?? 0, "photo", "photos");
  pair(changes.products_added?.length ?? 0, changes.products_removed?.length ?? 0, "product", "products");
  const repriced = changes.products_repriced?.length ?? 0;
  if (repriced) lines.push(`${count(repriced, "product has", "products have")} a new price.`);
  pair(changes.socials_added?.length ?? 0, changes.socials_removed?.length ?? 0, "social page", "social pages");
  return lines;
}

/** Whether a found item was kept already, by the key the API uses for its kind. */
export function wasKept(scan: BrandScan, kind: "colors" | "fonts" | "logos" | "products", key: string): boolean {
  const kept = scan.applied[kind];
  return Array.isArray(kept) && kept.some((k) => String(k).toLowerCase() === key.toLowerCase());
}

/** The line the scan keeps for a picture someone asked to copy, if any. */
function pictureLine(scan: BrandScan, url: string): { status?: string; reason?: string } | undefined {
  const media = scan.applied.media;
  if (!Array.isArray(media)) return undefined;
  return media.find((m) => typeof m === "object" && m !== null && (m as { url?: unknown }).url === url) as
    | { status?: string; reason?: string }
    | undefined;
}

/** A picture's copy into the media library: requested, copied, refused, or not asked for. */
export function pictureState(scan: BrandScan, url: string): "requested" | "copied" | "refused" | null {
  const status = pictureLine(scan, url)?.status;
  return status === "requested" || status === "copied" || status === "refused" ? status : null;
}

/** Why a picture could not be copied, in plain words, and whether ticking it again can help:
 * one refused for robots.txt, before a tick was enough (ADR-040), or whose site was down.
 * The API's list is ASK_AGAIN in mos/research/brand_scan.py. Null when not refused. */
export function copyRefusal(scan: BrandScan, url: string): { why: string; again: boolean } | null {
  const line = pictureLine(scan, url);
  if (line?.status !== "refused") return null;
  switch (line.reason) {
    case "robots_txt":
      return { why: "The site that serves it asks robots to stay out. Tick it again and we'll copy it for you.", again: true };
    case "unavailable":
      return { why: "Its site did not answer when we tried. Tick it again to try once more.", again: true };
    case "too_large":
      return { why: "It is larger than 2 MB. Upload a smaller copy in your Media library.", again: false };
    case "unsupported_type":
    case "not_a_picture":
      return { why: "It is not a PNG, JPEG or WebP picture.", again: false };
    case "http_status":
    case "unknown_host":
    case "too_many_redirects":
      return { why: "Its site did not hand it over when we asked. Upload it in your Media library instead.", again: false };
    default:
      return { why: "It could not be fetched from its address. Upload it in your Media library instead.", again: false };
  }
}

/** Where to show a picture the scan found from: our own copy when the scan made one (the site
 * may refuse pictures shown on other sites), else the site itself. */
export function pictureSrc(scan: BrandScan, url: string): string {
  return scan.picture_links?.[url] ?? url;
}
