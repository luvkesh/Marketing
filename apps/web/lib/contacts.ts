/**
 * The brand's contacts (backlog 6.5.1, 6.5.2): the people it may email or message, each
 * reachable on a channel only with an address, a current opt-in and an address that is not
 * on the organization's suppression list. Consent is recorded, never edited, and an opt-out
 * suppresses the address for every brand of the organization.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";
import { count } from "@/lib/numbers";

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
  const n = (v: number) => count(v);
  const parts = [`${n(total)} ${total === 1 ? "contact" : "contacts"}`];
  if (reachable.email !== undefined) parts.push(`${n(reachable.email)} can be emailed`);
  if (reachable.whatsapp !== undefined) parts.push(`${n(reachable.whatsapp)} on WhatsApp`);
  return parts.join(", ");
}

/** Contacts shown on one page of the list. */
export const CONTACTS_PER_PAGE = 100;
/** The API reads at most 100,000 contacts in (its ``offset`` limit). */
const LAST_PAGE = 1000;

/** The list's page from the address (``?page=3``): a whole number from 1, else the first. */
export function pageOf(value: string | string[] | undefined): number {
  const raw = Array.isArray(value) ? value[0] : value;
  if (!raw || !/^\d{1,4}$/.test(raw)) return 1;
  return Math.min(LAST_PAGE, Math.max(1, Number(raw)));
}

/**
 * One page of the list, read with one row more than it shows so the page knows whether
 * another follows: "Contacts 101 to 200 of 4,312" and which neighbours exist.
 */
export function pageOfList<T>(
  rows: T[],
  page: number,
  total: number | null,
): { shown: T[]; line: string | null; newer: number | null; older: number | null } {
  const shown = rows.slice(0, CONTACTS_PER_PAGE);
  const older = rows.length > CONTACTS_PER_PAGE && page < LAST_PAGE ? page + 1 : null;
  const newer = page > 1 ? page - 1 : null;
  if (older === null && newer === null) return { shown, line: null, newer, older };
  const from = (page - 1) * CONTACTS_PER_PAGE + 1;
  const to = from + shown.length - 1;
  const n = (v: number) => count(v);
  const line = shown.length === 0 ? "No more contacts." : `Contacts ${n(from)} to ${n(to)}${total !== null ? ` of ${n(total)}` : ""}, newest first.`;
  return { shown, line, newer, older };
}
