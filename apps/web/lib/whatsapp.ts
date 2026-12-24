/**
 * WhatsApp message templates (backlog 6.6.1): an approved WhatsApp broadcast becomes a
 * template submitted for Meta's review through the Action Gateway; the account's sync brings
 * Meta's review of every template, ours and those made in WhatsApp Manager. Only an approved
 * template is ever sent.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type Template = Schemas["WhatsAppTemplateOut"];

/** Languages offered first; Meta takes others in the same form (en, en_US, hi). */
export const LANGUAGES: readonly { code: string; label: string }[] = [
  { code: "en", label: "English" },
  { code: "en_US", label: "English (US)" },
  { code: "en_GB", label: "English (UK)" },
  { code: "hi", label: "Hindi" },
  { code: "mr", label: "Marathi" },
  { code: "ta", label: "Tamil" },
  { code: "te", label: "Telugu" },
  { code: "bn", label: "Bengali" },
];

export const CATEGORIES: readonly { code: "MARKETING" | "UTILITY"; label: string }[] = [
  { code: "MARKETING", label: "Marketing" },
  { code: "UTILITY", label: "Utility (about something the customer did)" },
];

/** One hint for both types, since it sits under a plain select. */
export const CATEGORY_HINT =
  "Marketing is for offers and news. Utility is for something the customer did, such as a booking or an order: Meta charges less for it and refuses offers in it.";

const STATUS: Record<string, { label: string; tone: Tone }> = {
  queued: { label: "Queued", tone: "info" },
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  unknown: { label: "Checking with WhatsApp", tone: "warning" },
  pending: { label: "In Meta's review", tone: "info" },
  approved: { label: "Approved by Meta", tone: "success" },
  rejected: { label: "Rejected by Meta", tone: "danger" },
  paused: { label: "Paused by Meta", tone: "warning" },
  disabled: { label: "Disabled by Meta", tone: "danger" },
  deleted: { label: "Deleted", tone: "neutral" },
  failed: { label: "Not submitted", tone: "danger" },
};

export const templateStatus = (status: string): { label: string; tone: Tone } =>
  STATUS[status] ?? { label: status, tone: "neutral" };

/** Statuses the workflow is still working on. */
export const IN_FLIGHT: ReadonlySet<string> = new Set(["queued", "awaiting_approval", "unknown"]);

/** A template name from a title: lower-case letters, digits and _, as Meta takes it. */
export function nameOf(title: string): string {
  return title
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 512);
}

export const NAME_PATTERN = "[a-z0-9_]{1,512}";

export interface Preview {
  header: string | null;
  body: string;
  footer: string | null;
  buttons: string[];
}

/** What a recipient would see, from the template's components as Meta keeps them. */
export function previewOf(components: Template["components"]): Preview {
  const out: Preview = { header: null, body: "", footer: null, buttons: [] };
  for (const part of components) {
    const kind = String(part.type ?? "").toUpperCase();
    const text = typeof part.text === "string" ? part.text : null;
    if (kind === "HEADER") out.header = text ?? `(${String(part.format ?? "media").toLowerCase()} header)`;
    else if (kind === "BODY") out.body = text ?? "";
    else if (kind === "FOOTER") out.footer = text;
    else if (kind === "BUTTONS" && Array.isArray(part.buttons)) {
      const buttons: unknown[] = part.buttons;
      out.buttons = buttons.map((b) => (b && typeof b === "object" && "text" in b ? String(b.text) : ""));
    }
  }
  return out;
}

/** Where it came from: content approved here, or WhatsApp Manager. */
export const sourceLine = (t: Pick<Template, "adaptation_id">): string =>
  t.adaptation_id ? "Made from approved content" : "Made in WhatsApp Manager";

export const languageLabel = (code: string): string => LANGUAGES.find((l) => l.code === code)?.label ?? code;

/** Accounts that take templates: the brand's WhatsApp accounts that are connected. */
export function templateAccounts<T extends { channel: string; status: string }>(accounts: T[]): T[] {
  return accounts.filter((a) => a.channel === "whatsapp" && a.status === "connected");
}

/** A broadcast's name in a picker: its header, or the start of its text. */
export function broadcastLabel(a: { version: number; copy: Record<string, unknown> }): string {
  const header = typeof a.copy.header === "string" ? a.copy.header.trim() : "";
  const body = typeof a.copy.text === "string" ? a.copy.text.trim() : "";
  const first = header || body || "Untitled broadcast";
  const short = first.length > 60 ? `${first.slice(0, 59)}…` : first;
  return `${short} (v${a.version})`;
}

/**
 * A template name short enough for a heading or a picker: Meta allows 512 characters with no
 * spaces, which would push the page sideways. The full name is shown where it can wrap.
 */
export function shortName(name: string, max = 60): string {
  return name.length > max ? `${name.slice(0, max - 1)}…` : name;
}

// Meta's rejected_reason values (developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/
// message_template_status_update, read 2026-12-22), in plain words with what to do next. A rejected template cannot be edited
// into approval under the same name: fix the text and submit it under a new name.
const REJECTED: Record<string, string> = {
  INVALID_FORMAT:
    "Meta found a formatting problem in it (often a variable at the very start or end, two variables side by side, or a broken placeholder).",
  ABUSIVE_CONTENT: "Meta judged the text abusive or against its commerce policy.",
  PROMOTIONAL: "Meta found promotional content its rules do not allow here; if it is an offer, submit it as marketing.",
  INCORRECT_CATEGORY: "Meta thinks the category is wrong: submit it again with the category it suits.",
  TAG_CONTENT_MISMATCH: "Meta thinks the category does not match the text: submit it again with the category it suits.",
  SCAM: "Meta judged the text could mislead people.",
  CATEGORY_NOT_AVAILABLE: "Meta does not offer this category in the customer's region.",
};
const NEXT = "Fix the text and submit it again under a new name.";

/** Why a template is where it is, in plain words: Meta's rejection codes are never shown as they are. */
export function templateReason(t: { status: string; reason: string | null }): string | null {
  if (!t.reason || t.status === "deleted") return null;
  const code = t.reason.trim().toUpperCase();
  if (t.status === "rejected" && /^[A-Z_]+$/.test(code)) {
    const said = REJECTED[code];
    if (said) return `${said} ${NEXT}`;
    if (code === "NONE" || code === "") return `Meta gave no reason. ${NEXT}`;
    return `Meta rejected it (${code.toLowerCase().replaceAll("_", " ")}). ${NEXT}`;
  }
  return t.reason;
}

