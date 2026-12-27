/**
 * The brand's websites and changes to their pages (backlog 6.1). A change is drafted against
 * the page as its CMS returns it, checked, approved by someone other than its writer, then
 * published through the Action Gateway and shown as published only once the CMS and the
 * public address show it. Protected pages (checkout, cart, account, legal, theme code and
 * zones the brand adds) are never changed here.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";
import { ROLE_PERMISSIONS, type Rights } from "@/lib/roles";

export type Site = Schemas["SiteOut"];
export type Zone = Schemas["ZoneOut"];
export type SitePage = Schemas["PageOut"];
export type PageDetail = Schemas["PageDetailOut"];
export type SiteChange = Schemas["SiteChangeOut"];
export type ChangeStatus = SiteChange["status"];

/** The page fields a change can set, in the order people read them. */
export const FIELDS = ["title", "body", "excerpt", "meta_title", "meta_description", "canonical"] as const;
export type FieldName = (typeof FIELDS)[number];

export const FIELD_LABEL: Record<FieldName, string> = {
  title: "Title",
  body: "Body (HTML)",
  excerpt: "Excerpt",
  meta_title: "Meta title",
  meta_description: "Meta description",
  canonical: "Canonical address",
};

export const CHANGE_STATUS: Record<ChangeStatus, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  in_review: { label: "In review", tone: "info" },
  approved: { label: "Approved", tone: "accent" },
  rejected: { label: "Rejected", tone: "danger" },
  superseded: { label: "Superseded", tone: "neutral" },
  queued: { label: "Queued", tone: "info" },
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  unknown: { label: "Checking", tone: "warning" },
  published: { label: "Published", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  rolled_back: { label: "Rolled back", tone: "neutral" },
};

/** A site's address names the site only: the app keeps its host and drops any page path. */
function siteOnly(address: string): boolean {
  try {
    const url = new URL(address.includes("://") ? address : `https://${address}`);
    return (url.pathname === "/" || url.pathname === "") && !url.search && !url.hash;
  } catch {
    return true; // the API says what is wrong with an address that does not parse
  }
}

/**
 * What is wrong with a new site's editor account and address, or null. An address typed
 * beside an editor account is refused, not dropped: the site's address is the account's.
 */
export function siteAddressProblem(account: string | null, address: string | null): string | null {
  if (!account && !address) return "Choose the website editor account, or write the site's address.";
  if (account && address) {
    return "Leave the address empty when you choose an editor account: the site's address is the one the account reports. To use your own address, choose None.";
  }
  if (address && !siteOnly(address)) {
    return "Write only the site's address, such as https://www.example.com, without a page, ? or #.";
  }
  return null;
}

/** Statuses on the way to the site: the workflow is still working on it. */
export const IN_FLIGHT: ReadonlySet<ChangeStatus> = new Set(["queued", "awaiting_approval", "unknown"]);

const SOURCE_LABEL: Record<Zone["source"], string> = {
  default: "always protected",
  platform: "protected by the CMS",
  brand: "added by the brand",
};

// A zone's address pattern in words: "**" + "/cart/**" is "every page under /cart", a
// pattern for "*.js" anywhere is "every .js file", one ending in "/privacy" is "every page
// ending in /privacy". A pattern of another shape is shown as it is.
export function patternWords(pattern: string): string {
  const file = pattern.match(/^(?:\*\*)?\/?\*\.([A-Za-z0-9]+)$/);
  if (file) return `every .${file[1]} file`;
  const under = pattern.match(/^(?:\*\*)?(\/[^*]+?)\/\*\*$/);
  if (under) return `every page under ${under[1]}`;
  const ending = pattern.match(/^\*\*(\/[^*]+)$/);
  if (ending) return `every page ending in ${ending[1]}`;
  return pattern;
}

/** "every page under /cart (always protected)" for a zone, or "theme files" for a kind of resource. */
export function zoneText(zone: Pick<Zone, "kind" | "pattern" | "source">): string {
  const what = zone.kind === "resource" ? `${zone.pattern.replaceAll("_", " ")} files` : patternWords(zone.pattern);
  return `${what} (${SOURCE_LABEL[zone.source]})`;
}

/**
 * The zones as listed: an area that is always protected and also protected by the CMS is one
 * line naming both ("every page under /cart (always protected, protected by the CMS)"), with
 * both reasons. Zones the brand added stay on their own line, since each can be removed.
 */
export function zoneLines<Z extends Pick<Zone, "kind" | "pattern" | "source" | "reason" | "id">>(
  zones: readonly Z[],
): { key: string; text: string; reason: string; zone: Z | null }[] {
  const out: { key: string; what: string; sources: Zone["source"][]; reasons: string[]; zone: Z | null }[] = [];
  const fixed = new Map<string, (typeof out)[number]>();
  for (const z of zones) {
    const what = z.kind === "resource" ? `${z.pattern.replaceAll("_", " ")} files` : patternWords(z.pattern);
    if (z.source === "brand") {
      out.push({ key: `brand-${z.id ?? z.pattern}`, what, sources: [z.source], reasons: [z.reason.trim()], zone: z });
      continue;
    }
    const key = `${z.kind}-${what}`;
    const line = fixed.get(key);
    if (line) {
      if (!line.sources.includes(z.source)) line.sources.push(z.source);
      const reason = z.reason.trim();
      if (reason && !line.reasons.includes(reason)) line.reasons.push(reason);
      continue;
    }
    const added = { key, what, sources: [z.source], reasons: [z.reason.trim()].filter(Boolean), zone: null };
    fixed.set(key, added);
    out.push(added);
  }
  return out.map((l) => ({
    key: l.key,
    text: `${l.what} (${l.sources.map((s) => SOURCE_LABEL[s]).join(", ")})`,
    reason: l.reasons.map((r) => (/[.!?]$/.test(r) ? r : `${r}.`)).join(" "),
    zone: l.zone,
  }));
}

/** Why a page is protected, as sentences: "Cart pages hold orders in progress. It covers every
 * page under /cart (always protected)." (not the reason with a bracket inside a bracket). */
export function zoneWhy(zone: Pick<Zone, "kind" | "pattern" | "source" | "reason">): string {
  const reason = zone.reason.trim();
  return `${reason}${/[.!?]$/.test(reason) ? "" : "."} It covers ${zoneText(zone)}.`;
}

/** What each check of a change looks at, in words (the API's keys are `html_allowed` and so on). */
export const CHECK_LABEL: Record<string, string> = {
  html_allowed: "Only allowed HTML",
  links_safe: "Safe links and images",
  one_h1: "One main heading",
  images_alt: "Every image has a description",
  canonical_same_site: "Canonical address on your site",
  prohibited_terms: "No words the brand avoids",
  claims_usable: "Claims are approved",
  figures_from_claims: "Figures come from approved claims",
  meta_lengths: "Title and description length",
  not_near_duplicate: "Not a copy of another page",
  not_cannibalizing: "Does not compete with your own page",
  trend_quota: "Within the limit of new pages",
};

export const checkLabel = (check: string): string => {
  const known = CHECK_LABEL[check];
  if (known) return known;
  const spaced = check.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
};

/**
 * The checks' overall result: a warning does not stop approval, so the API's result is
 * "passed", but the badge says so and the list opens to show it.
 */
export function checksSummary(qa: { outcome: string; checks: readonly { outcome: string }[] }): {
  label: string;
  tone: Tone;
  open: boolean;
} {
  if (qa.outcome === "failed") return { label: "Failed", tone: "danger", open: true };
  if (qa.outcome !== "passed") return { label: qa.outcome, tone: "danger", open: true };
  const warned = qa.checks.filter((c) => c.outcome === "warned").length;
  if (warned === 0) return { label: "Passed", tone: "success", open: false };
  return { label: `Passed with ${warned} warning${warned === 1 ? "" : "s"}`, tone: "warning", open: true };
}

/** The part of the page a finding is about: "Body (HTML)", "Image description", "Claim 2". */
export function findingField(field: string): string {
  if (field in FIELD_LABEL) return FIELD_LABEL[field as FieldName];
  if (field === "body.img.alt") return "Image description";
  const claim = field.match(/^claim_ids\[(\d+)\]$/);
  if (claim) return `Claim ${Number(claim[1]) + 1}`;
  const spaced = field.replaceAll(/[._]/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

const PAGE_KINDS: Readonly<Record<string, string>> = {
  page: "Page",
  post: "Blog post",
  product: "Product",
  collection: "Collection",
  category: "Category",
};

/** A page's kind in plain words ("Blog post"), never the website editor's code ("post"). */
export function pageKindLabel(kind: string): string {
  const known = PAGE_KINDS[kind];
  if (known) return known;
  const words = kind.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Page";
}

/** A kind as a choice for a new page: "Blog post, at /blog/…". */
export function pageKindOption(kind: string, template: string | undefined): string {
  return `${pageKindLabel(kind)}, at ${(template ?? "/{slug}").replace("{slug}", "…")}`;
}

export function changeKindLabel(change: Pick<SiteChange, "kind">): string {
  return change.kind === "new" ? "New page" : change.kind === "rollback" ? "Rollback" : "Update";
}

export interface FieldDiff {
  field: FieldName;
  before: string;
  after: string;
}

/**
 * The fields a change sets differently from the page as it was, in reading order. A new page
 * has no "before"; a rollback that empties a field shows it going to "".
 */
export function diffFields(before: Record<string, string> | null | undefined, after: Record<string, string>): FieldDiff[] {
  const was = before ?? {};
  const out: FieldDiff[] = [];
  for (const field of FIELDS) {
    const b = was[field] ?? "";
    const a = after[field] ?? (before ? b : "");
    if (a !== b) out.push({ field, before: b, after: a });
  }
  return out;
}

const escape = (value: string) =>
  value.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");

/**
 * The page as the change would show it, for a sandboxed frame (no scripts, no same origin):
 * the title as its heading, then the body. The page's own theme is not applied, and the
 * body is shown as written, which the frame's sandbox makes safe.
 */
export function previewDocument(fields: Record<string, string>): string {
  const title = fields.title ?? "";
  const body = fields.body ?? "";
  // A body that opens with the same main heading already shows the title (not twice).
  const opening = /^\s*<h1[^>]*>([\s\S]*?)<\/h1>/i.exec(body)?.[1];
  const ownHeading = opening !== undefined && opening.replace(/<[^>]*>/g, "").trim() === title.trim();
  return [
    "<!doctype html><html><head><meta charset=\"utf-8\">",
    `<title>${escape(title)}</title>`,
    // The frame cannot read the app's colour tokens, so it uses the browser's own light and
    // dark text colours (system colours, no raw values) on a see-through page.
    "<style>:root{color-scheme:light dark}body{font:15px/1.5 system-ui,sans-serif;margin:0;color:CanvasText;background:transparent}img{max-width:100%}.note{opacity:.65;font-size:12px;margin:0 0 8px}</style>",
    "</head><body>",
    `<p class="note">Preview${fields.meta_title ? `: ${escape(fields.meta_title)}` : ""}</p>`,
    ownHeading ? "" : `<h1>${escape(title)}</h1>`,
    body,
    "</body></html>",
  ].join("");
}

/** What a new page still needs before it can be saved as a draft (a title and a body), or null. */
export function newPageMissing(fields: Record<string, string | undefined>): string | null {
  const title = !(fields.title ?? "").trim();
  const body = !(fields.body ?? "").trim();
  if (title && body) return "A new page needs a title and a body. Write both, then save the draft.";
  if (title) return "A new page needs a title. Write one, then save the draft.";
  if (body) return "A new page needs a body: write the page's text in Body (HTML), then save the draft.";
  return null;
}

/** Whether a change's newest checks passed (only such a change can be approved). */
const checksPassed = (change: Pick<SiteChange, "qa">) => change.qa?.outcome === "passed";

/**
 * What a person can do with a change now, given their rights and whether they wrote it.
 * `decide` shows the decision (Reject); `approve` adds Approve, only when the checks passed,
 * as the API refuses it otherwise. `redraft`: a change in review whose checks failed is
 * edited and sent again (the new draft takes its place).
 */
export function changeActions(
  change: Pick<SiteChange, "status" | "kind" | "created_by" | "qa">,
  rights: Rights,
  me: string,
): { submit: boolean; decide: boolean; approve: boolean; redraft: boolean; publish: boolean; rollBack: boolean } {
  const decide = change.status === "in_review" && rights.has("content.approve") && change.created_by !== me;
  return {
    submit: change.status === "draft" && rights.has("creative.write"),
    decide,
    approve: decide && checksPassed(change),
    redraft:
      change.status === "in_review" && !checksPassed(change) && change.kind !== "rollback" && rights.has("creative.write"),
    publish: change.status === "approved" && rights.has("actions.execute"),
    rollBack: change.status === "published" && change.kind !== "rollback" && rights.has("actions.execute"),
  };
}

/** A sentence on where a change stands, for its page. */
export function changeStatusText(change: Pick<SiteChange, "status" | "reason" | "kind" | "qa">): string {
  switch (change.status) {
    case "draft":
      return "A draft: nothing changes on the site. Send it for review to run its checks.";
    case "in_review":
      return checksPassed(change)
        ? "Waiting for a person who did not write it to approve or reject it."
        : "Its checks failed, so it cannot be approved. Edit it and check again: the new draft takes its place.";
    case "approved":
      return "Approved. Publishing sends it out as you, after your controls check it.";
    case "rejected":
      return "Rejected. Draft the page again to try another change.";
    case "superseded":
      return "A newer draft of this page took its place.";
    case "queued":
      return "On its way: your controls check it, then it goes to the site.";
    case "awaiting_approval":
      return "A policy rule asked for an approval before it goes out.";
    case "unknown":
      return change.reason ?? "The website editor did not answer; the next attempt asks it first.";
    case "published":
      return change.kind === "rollback"
        ? "Published: the website editor and the live page show the page as it was."
        : "Published: the website editor and the live page show it.";
    case "failed":
      return change.reason ?? "It did not go out.";
    case "rolled_back":
      return "Rolled back: the page reads as it did before this change.";
  }
}

type EditorAccount = Pick<Schemas["AccountOut"], "id" | "platform" | "status">;
type EditorConnector = Pick<Schemas["ConnectorOut"], "platform" | "actions">;

/**
 * The accounts a site can be changed through: connected, on a platform that changes
 * website pages (a CMS). A page-speed or search-data account is also on the website
 * channel but edits nothing, so the API refuses it (``not_a_cms``) and it is not offered.
 */
export function editorAccounts<A extends EditorAccount>(accounts: A[], connectors: EditorConnector[]): A[] {
  const editors = new Set(connectors.filter((c) => c.actions.includes("website.content_update")).map((c) => c.platform));
  return accounts.filter((a) => a.status === "connected" && editors.has(a.platform));
}

/**
 * A `protected_zone` refusal with its zone said in words ("every page under /checkout (always
 * protected)") in place of the pattern, before the form shows it as a detail.
 */
export function plainZone<E>(error: E): E {
  if (!error || typeof error !== "object") return error;
  const problem = error as { code?: unknown; detail?: unknown };
  if (problem.code !== "protected_zone" || !problem.detail || typeof problem.detail !== "object") return error;
  const detail = problem.detail as { zone?: unknown };
  const zone = detail.zone as Partial<Pick<Zone, "kind" | "pattern" | "source">> | undefined;
  if (!zone || typeof zone.pattern !== "string") return error;
  const words =
    zone.kind && zone.source && zone.source in SOURCE_LABEL
      ? zoneText(zone as Pick<Zone, "kind" | "pattern" | "source">)
      : patternWords(zone.pattern);
  return { ...problem, detail: { ...detail, zone: { ...zone, pattern: words } } } as E;
}

/** A team member as the API lists them, for saying who may approve a change. */
type TeamMember = {
  user_id: string;
  name?: string | null;
  email: string;
  role: string;
  status: string;
  brand_ids?: readonly string[] | null;
};

/**
 * Who, other than the writer, may approve or reject a change in review on this brand:
 * active members whose built-in role reviews site changes and who work on the brand. A
 * custom role is not counted (its rights are not known here). The API checks again.
 */
export function changeReviewers(members: readonly TeamMember[], brandId: string, writer: string): TeamMember[] {
  return members.filter(
    (m) =>
      m.status === "active" &&
      m.user_id !== writer &&
      (ROLE_PERMISSIONS[m.role]?.has("content.approve") ?? false) &&
      (m.brand_ids == null || m.brand_ids.includes(brandId)),
  );
}

/** What the writer of a change in review reads: who it waits for, or what to do when
 * nobody else on the team may approve website changes. */
export function ownReviewText(reviewers: readonly TeamMember[]): { text: string; invite: boolean } {
  if (reviewers.length === 0) {
    return {
      text: "You wrote it, and nobody else on your team may approve website changes: only owners, admins and approvers can. Invite one on Team, or give a teammate one of those roles.",
      invite: true,
    };
  }
  const names = reviewers.slice(0, 3).map((m) => m.name?.trim() || m.email);
  const more = reviewers.length > 3 ? ` or ${reviewers.length - 3} more` : "";
  const who = names.length === 1 ? names[0]! : `${names.slice(0, -1).join(", ")} or ${names.at(-1)!}`;
  return { text: `You wrote it, so it waits for ${who}${more} to approve or reject it.`, invite: false };
}

/** A change in review with the site it is on, as Home and Approvals list them. */
export type ChangeInReview = { site: { id: string; name: string }; change: SiteChange };

/**
 * The changes in review this person may approve (not their own, and their checks passed),
 * how many of their own wait for someone else, and how many of their own failed their
 * checks and wait for them to edit and check again. A change whose checks failed cannot be
 * approved, so it never waits for anyone's yes (w1-7). Only roles that review site changes
 * get any to decide.
 */
export function reviewsWaiting(
  rows: readonly ChangeInReview[],
  rights: Rights,
  me: string | null,
): { forYou: ChangeInReview[]; yours: number; toFix: ChangeInReview[] } {
  const mine = (r: ChangeInReview) => me !== null && r.change.created_by === me;
  const passed = rows.filter((r) => checksPassed(r.change));
  const others = passed.filter((r) => !mine(r));
  const toFix = rights.has("creative.write") ? rows.filter((r) => mine(r) && !checksPassed(r.change) && r.change.kind !== "rollback") : [];
  return { forYou: rights.has("content.approve") ? others : [], yours: passed.filter(mine).length, toFix };
}
