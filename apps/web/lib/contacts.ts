/**
 * The brand's contacts (backlog 6.5.1, 6.5.2): the people it may email or message, each
 * reachable on a channel only with an address, a current opt-in and an address that is not
 * on the organization's suppression list. Consent is recorded, never edited, and an opt-out
 * suppresses the address for every brand of the organization.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";
import { count } from "./numbers";
import { searchText } from "./search-text";

export type Contact = Schemas["ContactOut"];
export type ContactDetail = Schemas["ContactDetailOut"];
export type ChannelState = Schemas["ChannelStateOut"];
export type Suppression = Schemas["SuppressionOut"];
export type Channel = "email" | "whatsapp";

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

/** Whether the contact can be reached on a channel now, and if not why. An email stop a
 * person recorded ("asked by phone") is "Asked to stop email", not "Unsubscribed" (the link).
 * The API reads that from the suppression itself: the newest consent may be a later opt-in,
 * which changes nothing about how they stopped (t2-13, t4-28). */
export function reach(
  state: (Pick<ChannelState, "reachable" | "why" | "suppressed"> & { suppressed_by_person?: boolean }) | undefined,
): { label: string; tone: Tone } {
  if (!state) return { label: "No address", tone: "neutral" };
  if (state.reachable) return { label: "Can be reached", tone: "success" };
  const why = state.why ?? "no_consent";
  if (why === "suppressed" && state.suppressed) {
    const byPerson = state.suppressed === "unsubscribe" && state.suppressed_by_person === true;
    return { label: byPerson ? "Asked to stop email" : suppressionLabel(state.suppressed), tone: "danger" };
  }
  return { label: WHY[why], tone: why === "no_address" ? "neutral" : why === "no_consent" ? "warning" : "danger" };
}

/** A stop recorded for good: an opt-out, or an address on the do-not-contact list. */
export const stopped = (state: Pick<ChannelState, "why"> | undefined): boolean =>
  state?.why === "opted_out" || state?.why === "suppressed";

/**
 * The list's badge for someone no channel can reach: "Asked to stop" (and how) when a
 * channel holds a stop, "Has not agreed" when they simply never agreed.
 */
export function unreachableBadge(channels: Partial<Record<Channel, ChannelState>>): { label: string; tone: Tone } {
  const held = (["email", "whatsapp"] as const).map((c) => channels[c]).filter((s) => s && s.why !== "no_address");
  const stop = held.find((s) => stopped(s));
  if (stop) return held.every((s) => stopped(s)) ? { label: "Asked to stop", tone: "danger" } : reach(stop);
  return { label: "Has not agreed", tone: "warning" };
}

/**
 * A do-not-contact row's address: the phone number for a WhatsApp block and the email for
 * an email one (never the other channel's address), and the reason a person typed, if any.
 */
export function suppressionRow(s: Suppression): { label: string; address: string; note: string | null; demo: boolean } {
  const c = s.contact;
  // An email stop a person recorded keeps the reason "unsubscribe"; its source says how.
  const byPerson = s.reason === "unsubscribe" && s.source.startsWith("opt-out recorded (") && s.source !== "opt-out recorded (unsubscribe)";
  const label = byPerson ? "Asked to stop email" : suppressionLabel(s.reason);
  const address = c ? (s.channel === "whatsapp" ? c.phone : c.email) : null;
  const note = s.reason === "manual" && s.source.startsWith("manual: ") ? s.source.slice("manual: ".length) : null;
  // The list keeps only a fingerprint of an address no contact has, so it cannot show it;
  // it can still say what kind of address it is and that a person typed it (w1-10).
  const unknown =
    s.reason === "manual"
      ? s.channel === "whatsapp"
        ? "A WhatsApp number added by hand (no contact has it, so only its fingerprint is kept)"
        : "An email address added by hand (no contact has it, so only its fingerprint is kept)"
      : s.channel === "whatsapp"
        ? "A WhatsApp number no contact of this brand has"
        : "An email address no contact of this brand has";
  return {
    label,
    address: address ? (s.channel === "whatsapp" ? formatPhone(address) : address) : unknown,
    note,
    // A sample contact's address: badged, as every piece of demo data is (rule 8).
    demo: c?.data_realm === "demo",
  };
}

/**
 * A phone number kept as +<digits>, written the way people read it: +91 98450 12345 for
 * India, +1 415 555 2671 for North America; other countries' numbers as kept.
 */
export function formatPhone(phone: string): string {
  const india = /^\+91(\d{5})(\d{5})$/.exec(phone);
  if (india) return `+91 ${india[1]} ${india[2]}`;
  const nanp = /^\+1(\d{3})(\d{3})(\d{4})$/.exec(phone);
  if (nanp) return `+1 ${nanp[1]} ${nanp[2]} ${nanp[3]}`;
  return phone;
}

export const METHOD_LABEL: Record<string, string> = {
  manual: "Recorded by a person",
  import: "Imported",
  form: "Sign-up form",
  double_opt_in: "Confirmed by email",
  unsubscribe: "Unsubscribe link",
  whatsapp_stop: "WhatsApp STOP",
  marketing_stopped: "Stopped marketing messages in WhatsApp",
  resubscribe: "Subscribed again from the unsubscribe page",
  whatsapp_start: "WhatsApp START",
};

export const methodLabel = (method: string): string => METHOD_LABEL[method] ?? method;

const CAMPAIGN_ID = /\bemail campaign [0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi;

/**
 * A consent record's evidence as a person reads it. Records written before the campaign's
 * name was kept say "email campaign <id>": the id means nothing to a person, so it reads
 * "an email campaign" instead.
 */
export const evidenceText = (evidence: string): string => evidence.replace(CAMPAIGN_ID, "an email campaign");

/** The answer after "Take off the list", shown above the list (the lifted row is gone). */
export const LIFTED_LINE =
  "Taken off the list. Marketing still waits until they agree again: record their yes on their contact page.";

/** The page's `?lifted=` after an entry was taken off the do-not-contact list, or null. */
export function liftedLine(query: Param): string | null {
  const channel = Array.isArray(query) ? query[0] : query;
  return channel === "email" || channel === "whatsapp" ? LIFTED_LINE : null;
}

/** How a contact came to be. A WhatsApp sender has no opt-in: writing is not consent. */
export const SOURCE_LABEL: Record<string, string> = {
  manual: "added by a person",
  import: "imported",
  form: "sign-up form",
  whatsapp: "wrote to the brand on WhatsApp",
  ad_form: "sent the form in an ad",
};

export const sourceLabel = (source: string): string => SOURCE_LABEL[source] ?? source;

/** Tags as typed: comma separated, lower-case, a leading "#" dropped (the app writes tags
 * as #goa itself), blanks and repeats dropped. */
export function tagsOf(value: string): string[] {
  return [
    ...new Set(
      value
        .split(",")
        .map((t) => t.trim().toLowerCase().replace(/^#+/, "").trim())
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

/** Contacts shown on one page of the list. */
export const CONTACTS_PER_PAGE = 100;
/** The sample contacts' tags and counts (absent from older API responses). */
export function sampleTags(demo: object): Record<string, number> {
  return "tags" in demo && demo.tags && typeof demo.tags === "object" ? (demo.tags as Record<string, number>) : {};
}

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

/**
 * `sample`: the list shows sample (demo) contacts instead of real ones, as the counts above
 * it do, so a count and the list it opens always cover the same people (rule 8).
 */
export type ContactFilter = { q: string; tag: string; reach: string; page: number; sample?: boolean };

type Param = string | string[] | undefined;
const first = (v: Param): string => (Array.isArray(v) ? v[0] : v) ?? "";

/** The list's filters from the address (`?q=asha&tag=goa&reach=no-email&page=2&data=demo`); anything odd is dropped. */
export function filterOf(query: { q?: Param; tag?: Param; reach?: Param; page?: Param; data?: Param }): ContactFilter {
  const reach = first(query.reach);
  const raw = first(query.page);
  const page = /^\d{1,4}$/.test(raw) ? Math.min(LAST_PAGE, Math.max(1, Number(raw))) : 1;
  return {
    q: searchText(first(query.q), 320),
    tag: first(query.tag).trim().toLowerCase().slice(0, 40),
    reach: REACH_CHOICES.some((c) => c.value === reach) ? reach : "",
    page,
    ...(first(query.data) === "demo" ? { sample: true } : {}),
  };
}

/** The API's query for a filter (without paging). */
export function apiFilter(f: ContactFilter): {
  q?: string;
  tag?: string;
  reachable_on?: Channel;
  unreachable_on?: Channel;
  data_realm: "live" | "demo";
} {
  const out: { q?: string; tag?: string; reachable_on?: Channel; unreachable_on?: Channel; data_realm: "live" | "demo" } = {
    data_realm: f.sample ? "demo" : "live",
  };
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
  if (f.sample) search.set("data", "demo");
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
export function retagLine(r: Retagged, removing = false): string {
  const n = count;
  const people = (v: number) => `${n(v)} ${v === 1 ? "contact" : "contacts"}`;
  if (r.matched === 0) return "No contacts matched, so nothing changed.";
  const parts = [`Tags changed on ${people(r.changed)}`];
  if (r.unchanged) parts.push(`${people(r.unchanged)} ${removing ? "did not have them" : "already had them"}`);
  if (r.too_many_tags) parts.push(`${people(r.too_many_tags)} left as they were (20 tags is the most)`);
  if (r.not_found) parts.push(`${people(r.not_found)} no longer here`);
  return `${parts.join(", ")}.`;
}

export type TimelineItem = Schemas["TimelineItemOut"];
export type OrderTotal = Schemas["OrderTotalOut"];

/** The badge tone of a timeline item. An opt-in recorded while the address stays on the
 * do-not-contact list (status `still_suppressed`) lets nothing be sent: a warning, not green. */
export function timelineTone(item: TimelineItem): Tone {
  if (item.status === "still_suppressed") return "warning";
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

/** The bulk change's "On" choice for everyone the list covers: "All 12", "All 3 that match", "The 1 that matches". */
export function everyoneLabel(total: number, isNarrowed: boolean): string {
  if (!isNarrowed) return total === 1 ? "The 1 contact" : `All ${count(total)}`;
  return total === 1 ? "The 1 that matches" : `All ${count(total)} that match`;
}

type Imported = Schemas["mos__api__contacts_routes__ImportOut"];

/**
 * What an import did: the headline counts the rows taken in (skipped rows are told apart),
 * and each line has its own plural.
 */
export function importLines(r: Imported): { ok: string; details: string[] } {
  const rows = (v: number) => `${count(v)} ${v === 1 ? "row" : "rows"}`;
  const taken = r.rows - r.invalid_count;
  const ok = r.invalid_count
    ? `Imported ${rows(taken)}, skipped ${count(r.invalid_count)}.`
    : `Imported ${rows(taken)}.`;
  const details = [
    `${count(r.created)} added, ${count(r.updated)} updated, ${count(r.unchanged)} unchanged.`,
    ...repeatedLine(r),
    ...(r.without_evidence
      ? [`${rows(r.without_evidence)} had an opt-in without evidence or a notice: not reachable.`]
      : []),
    ...(r.suppressed
      ? [`${rows(r.suppressed)} ${r.suppressed === 1 ? "is" : "are"} on the do-not-contact list and stay${r.suppressed === 1 ? "s" : ""} there.`]
      : []),
    ...(r.ignored_columns.length ? [`Columns not read: ${r.ignored_columns.join(", ")}.`] : []),
    ...r.invalid.map((p) => `Line ${p.line} skipped: ${p.reason}.`),
  ];
  return { ok, details };
}

/** The API's 409 for an address another contact has: which address, and who has it. */
export function existsLine(detail: unknown): string {
  const d = (detail ?? {}) as { field?: unknown; name?: unknown };
  const what = d.field === "phone" ? "phone number" : d.field === "email" ? "email address" : "address";
  const who = typeof d.name === "string" && d.name ? ` (${d.name})` : "";
  return `This brand already has a contact with that ${what}${who}. Search for it in the list to open them.`;
}

/** The longest name the API keeps (`MAX_NAME` in mos.contacts.service). */
export const MAX_NAME = 200;

/**
 * Where consent stands on each channel now, in words that tell marketing apart from
 * service: a WhatsApp reply to the person's own message is allowed for 24 hours without a
 * marketing agreement.
 */
export function consentNow(
  channels: Partial<Record<Channel, ChannelState>>,
): { channel: Channel; text: string }[] {
  return (["email", "whatsapp"] as const).map((channel) => {
    const state = channels[channel];
    const why = state?.reachable ? null : (state?.why ?? "no_address");
    const text =
      why === null
        ? channel === "email"
          ? "Agreed to marketing email."
          : "Agreed to marketing on WhatsApp."
        : why === "no_address"
          ? channel === "email"
            ? "No email address."
            : "No phone number."
          : why === "no_consent"
            ? channel === "email"
              ? "No marketing agreement, so no marketing email."
              : "No marketing agreement, so no broadcasts. Replies to their own messages are allowed for 24 hours."
            : why === "suppressed"
              ? `${reach(state).label}: on the do-not-contact list, so no marketing, even if they agree again.`
              : "Asked to stop, so no marketing.";
    return { channel, text };
  });
}
