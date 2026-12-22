/**
 * The brand's contacts (backlog 6.5.1, 6.5.2): the people it may email or message, each
 * reachable on a channel only with an address, a current opt-in and an address that is not
 * on the organization's suppression list. Consent is recorded, never edited, and an opt-out
 * suppresses the address for every brand of the organization.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";
import { count } from "./numbers";

export type Contact = Schemas["ContactOut"];
export type ContactDetail = Schemas["ContactDetailOut"];
export type ChannelState = Schemas["ChannelStateOut"];
export type Suppression = Schemas["SuppressionOut"];
export type Channel = "email" | "whatsapp";

/** People's details: `contacts.read` and `contacts.manage`. */
export const CONTACT_ROLES: readonly string[] = ["owner", "admin", "marketer"];

export const CHANNEL_LABEL: Record<Channel, string> = { email: "Email", whatsapp: "WhatsApp" };

export const SUPPRESSION_REASON: Record<string, string> = {
  unsubscribe: "Unsubscribed",
  hard_bounce: "Bounced for good",
  complaint: "Marked as spam",
  whatsapp_opt_out: "Asked to stop on WhatsApp",
  manual: "Added by a person",
};

export const suppressionLabel = (reason: string): string => SUPPRESSION_REASON[reason] ?? reason;

const WHY: Record<NonNullable<ChannelState["why"]>, string> = {
  no_address: "No address",
  no_consent: "Has not agreed",
  opted_out: "Asked to stop",
  suppressed: "On do-not-contact list",
};

/** Whether the contact can be reached on a channel now, and if not why. */
export function reach(state: ChannelState | undefined): { label: string; tone: Tone } {
  if (!state) return { label: "No address", tone: "neutral" };
  if (state.reachable) return { label: "Can be reached", tone: "success" };
  const why = state.why ?? "no_consent";
  if (why === "suppressed" && state.suppressed) return { label: suppressionLabel(state.suppressed), tone: "danger" };
  return { label: WHY[why], tone: why === "no_address" ? "neutral" : why === "no_consent" ? "warning" : "danger" };
}

export const METHOD_LABEL: Record<string, string> = {
  manual: "Recorded by a person",
  import: "Imported",
  form: "Sign-up form",
  double_opt_in: "Confirmed by email",
  unsubscribe: "Unsubscribe link",
  whatsapp_stop: "WhatsApp STOP",
};

export const methodLabel = (method: string): string => METHOD_LABEL[method] ?? method;

/** How a contact came to be. A WhatsApp sender has no opt-in: writing is not consent. */
export const SOURCE_LABEL: Record<string, string> = {
  manual: "added by a person",
  import: "imported",
  form: "sign-up form",
  whatsapp: "wrote to the brand on WhatsApp",
};

export const sourceLabel = (source: string): string => SOURCE_LABEL[source] ?? source;

/** Tags as typed: comma separated, lower-case, blanks and repeats dropped. */
export function tagsOf(value: string): string[] {
  return [
    ...new Set(
      value
        .split(",")
        .map((t) => t.trim().toLowerCase())
        .filter(Boolean),
    ),
  ];
}

/** "1,204 contacts, 980 can be emailed". */
export function summaryLine(total: number, reachable: Record<string, number>): string {
  const n = count;
  const parts = [`${n(total)} ${total === 1 ? "contact" : "contacts"}`];
  if (reachable.email !== undefined) parts.push(`${n(reachable.email)} can be emailed`);
  if (reachable.whatsapp !== undefined) parts.push(`${n(reachable.whatsapp)} on WhatsApp`);
  return parts.join(", ");
}

/** Exporting contacts as a file: `contacts.export`, owners and admins only. */
export const EXPORT_ROLES: readonly string[] = ["owner", "admin"];

/** Contacts shown on one page of the list. */
export const CONTACTS_PER_PAGE = 100;
/** The API reads at most 100,000 contacts in (its `offset` limit). */
const LAST_PAGE = 1000;

/** Who the list shows, by whether a channel can reach them now. */
export const REACH_CHOICES = [
  { value: "", label: "Everyone" },
  { value: "email", label: "Emailable" },
  { value: "whatsapp", label: "On WhatsApp" },
  { value: "no-email", label: "Not emailable" },
  { value: "no-whatsapp", label: "Not on WhatsApp" },
] as const;

export type ContactFilter = { q: string; tag: string; reach: string; page: number };

type Param = string | string[] | undefined;
const first = (v: Param): string => (Array.isArray(v) ? v[0] : v) ?? "";

/** The list's filters from the address (`?q=asha&tag=goa&reach=no-email&page=2`); anything odd is dropped. */
export function filterOf(query: { q?: Param; tag?: Param; reach?: Param; page?: Param }): ContactFilter {
  const reach = first(query.reach);
  const raw = first(query.page);
  const page = /^\d{1,4}$/.test(raw) ? Math.min(LAST_PAGE, Math.max(1, Number(raw))) : 1;
  return {
    q: first(query.q).trim().slice(0, 320),
    tag: first(query.tag).trim().toLowerCase().slice(0, 40),
    reach: REACH_CHOICES.some((c) => c.value === reach) ? reach : "",
    page,
  };
}

/** The API's query for a filter (without paging). */
export function apiFilter(f: ContactFilter): {
  q?: string;
  tag?: string;
  reachable_on?: Channel;
  unreachable_on?: Channel;
} {
  const out: { q?: string; tag?: string; reachable_on?: Channel; unreachable_on?: Channel } = {};
  if (f.q) out.q = f.q;
  if (f.tag) out.tag = f.tag;
  if (f.reach === "email" || f.reach === "whatsapp") out.reachable_on = f.reach;
  if (f.reach === "no-email") out.unreachable_on = "email";
  if (f.reach === "no-whatsapp") out.unreachable_on = "whatsapp";
  return out;
}

export const narrowed = (f: ContactFilter): boolean => Boolean(f.q || f.tag || f.reach);

/** The address of the list with this filter (and page, from 2). */
export function listHref(base: string, f: ContactFilter, page = 1, path = "contacts"): string {
  const search = new URLSearchParams();
  if (f.q) search.set("q", f.q);
  if (f.tag) search.set("tag", f.tag);
  if (f.reach) search.set("reach", f.reach);
  if (page > 1) search.set("page", String(page));
  const s = search.toString();
  return `${base}/${path}${s ? `?${s}` : ""}`;
}

/** "Contacts 101 to 200 of 1,204, newest first." and the pages either side, if any. */
export function pageLine(
  total: number,
  page: number,
  shown: number,
): { line: string; newer: number | null; older: number | null } {
  const n = count;
  if (total === 0 || shown === 0) {
    // Past the end (?page=5 of 3): the way back goes to the last page that has contacts.
    const last = Math.max(1, Math.min(LAST_PAGE, Math.ceil(total / CONTACTS_PER_PAGE)));
    return { line: "", newer: page > 1 ? Math.min(page - 1, last) : null, older: null };
  }
  const from = (page - 1) * CONTACTS_PER_PAGE + 1;
  const to = from + shown - 1;
  const line = total <= CONTACTS_PER_PAGE && page === 1 ? "" : `Contacts ${n(from)} to ${n(to)} of ${n(total)}, newest first.`;
  return {
    line,
    newer: page > 1 ? page - 1 : null,
    older: to < total && page < LAST_PAGE ? page + 1 : null,
  };
}

/** The longest tag the API keeps (`MAX_TAG` in mos.contacts.models). */
export const MAX_TAG = 40;

/** The refusal for a tag that is too long, said before the API is asked; none when all fit. */
export function longTag(tags: readonly string[]): string | undefined {
  const long = tags.find((t) => t.length > MAX_TAG);
  if (!long) return undefined;
  const shown = long.length > 24 ? `${long.slice(0, 24)}…` : long;
  return `Each tag can be at most ${MAX_TAG} characters. "${shown}" has ${long.length}.`;
}

/**
 * What recording a consent did, from the channel's state afterwards: an opt-in does not lift
 * a do-not-contact entry, so the person is told the address still gets nothing.
 */
export function consentLine(
  status: "opted_in" | "opted_out",
  after: Pick<Schemas["ChannelStateOut"], "reachable" | "why"> | undefined,
): string {
  if (status === "opted_out") return "Recorded that they asked to stop. The address is on the do-not-contact list.";
  if (after?.why === "suppressed") {
    return "Recorded that they agreed. They are still on the do-not-contact list, so nothing is sent to them.";
  }
  if (after?.why === "no_address") return "Recorded that they agreed. There is no address on this channel yet, so nothing is sent.";
  return "Recorded that they agreed.";
}

/**
 * The rows of an import that named a contact an earlier row of the same file named, and were
 * merged into it, so the counts add up to the rows. The API's counts are per contact
 * (rows = added + updated + unchanged + repeated + skipped).
 */
export function repeatedLine(r: { rows: number; created: number; updated: number; unchanged: number; invalid_count: number }): string[] {
  const repeated = r.rows - r.created - r.updated - r.unchanged - r.invalid_count;
  if (repeated <= 0) return [];
  return [
    repeated === 1
      ? "1 row named a contact an earlier row already named, so it was merged into that contact."
      : `${count(repeated)} rows named a contact an earlier row already named, so they were merged into those contacts.`,
  ];
}

export type Retagged = Schemas["RetagOut"];

/** What a bulk tag change did, in one sentence. */
export function retagLine(r: Retagged): string {
  const n = count;
  const people = (v: number) => `${n(v)} ${v === 1 ? "contact" : "contacts"}`;
  if (r.matched === 0) return "No contacts matched, so nothing changed.";
  const parts = [`Tags changed on ${people(r.changed)}`];
  if (r.unchanged) parts.push(`${people(r.unchanged)} already had them`);
  if (r.too_many_tags) parts.push(`${people(r.too_many_tags)} left as they were (20 tags is the most)`);
  if (r.not_found) parts.push(`${people(r.not_found)} no longer here`);
  return `${parts.join(", ")}.`;
}

export type TimelineItem = Schemas["TimelineItemOut"];
export type OrderTotal = Schemas["OrderTotalOut"];

/** The badge tone of a timeline item. */
export function timelineTone(item: TimelineItem): Tone {
  const bad = ["failed", "bounce", "complaint", "unsubscribe", "opted_out", "expired", "refunded"];
  if (item.status && bad.includes(item.status)) return "danger";
  if (item.kind === "order" || item.status === "recovered" || item.status === "read") return "success";
  if (item.kind === "consent") return item.status === "opted_in" ? "success" : "danger";
  if (item.status === "skipped" || item.status === "unknown") return "warning";
  return "neutral";
}

/** Where a timeline item's record is shown in the app, when it has a page. */
export function timelineHref(base: string, item: TimelineItem): string | null {
  if (!item.ref_id) return null;
  if (item.ref_type === "email_campaign") return `${base}/email/${item.ref_id}`;
  if (item.ref_type === "whatsapp_broadcast") return `${base}/whatsapp/broadcasts/${item.ref_id}`;
  return null;
}

/** The order status words: paid, part refunded, refunded. */
export const ORDER_STATUS: Record<string, string> = {
  paid: "Paid",
  part_refunded: "Part refunded",
  refunded: "Refunded",
};
