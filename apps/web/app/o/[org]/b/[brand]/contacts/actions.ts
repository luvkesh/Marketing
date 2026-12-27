"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { isProblem } from "@mos/api-client";

import { api } from "@/lib/api";
import { type DecodedCsv, readCsvFile } from "@/lib/csv-file";
import {
  apiFilter,
  consentLine,
  existsLine,
  filterOf,
  importLines,
  longTag,
  retagLine,
  tagsOf,
} from "@/lib/contacts";
import { type FieldLabels, type FormState, optional, plainReason, problemState, text } from "@/lib/form";
import { defaultCallingCode } from "@/lib/preferences-server";

/** The forms' own labels for the API's field names, so a refusal names what the person sees. */
const ADD_LABELS: FieldLabels = { tags: "Tags", name: "Name", email: "Email", phone: "Phone", evidence: "How we know", notice_version: "Notice they saw" };
const IMPORT_LABELS: FieldLabels = { tags: "Tags for everyone", notice_version: "Notice they saw", csv: "File" };
const CONSENT_LABELS: FieldLabels = { evidence: "How we know", notice_version: "Notice they saw" };
const SUPPRESS_LABELS: FieldLabels = { address: "Address", note: "Why" };
const RETAG_LABELS: FieldLabels = { add: "Tag names", remove: "Tag names", contact_ids: "Ticked contacts" };

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/contacts`;
const realm = (form: FormData): "live" | "demo" => (form.get("demo") === "on" ? "demo" : "live");
const METHODS = ["manual", "form", "double_opt_in"] as const;
const method = (form: FormData): (typeof METHODS)[number] =>
  METHODS.find((m) => m === text(form, "method")) ?? "manual";

/**
 * A refused contact in words about this contact: which address another contact already has
 * (and whose it is), and what is wrong with a phone number (too short, too long), not always
 * "add the country code".
 */
function contactProblem(error: unknown, labels: FieldLabels): FormState {
  if (isProblem(error) && error.code === "contact_exists") return { error: existsLine(error.detail) };
  if (isProblem(error) && error.code === "invalid_phone" && error.title) return { error: `Phone: ${plainReason(error.title)}` };
  return problemState(error, undefined, labels);
}

/** Adds one person, with their opt-in to email when they gave one and we can say how. */
export async function addContact(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const agreed = form.get("email_opt_in") === "on";
  const evidence = text(form, "evidence");
  const notice = optional(form, "notice_version");
  if (agreed && (!evidence || !notice)) {
    return { error: "Say how they agreed to email and which notice they saw, or leave the opt-in unticked." };
  }
  const tags = tagsOf(text(form, "tags"));
  const tooLong = longTag(tags);
  if (tooLong) return { error: tooLong };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      email: optional(form, "email"),
      phone: optional(form, "phone"),
      name: optional(form, "name"),
      tags,
      data_realm: realm(form),
      default_calling_code: await defaultCallingCode(client, org),
      consent: agreed
        ? [{ channel: "email", status: "opted_in", method: method(form), evidence, notice_version: notice }]
        : [],
    },
  });
  if (result.error) return contactProblem(result.error, ADD_LABELS);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.id}`);
}

/** A CSV file's contacts; the counts say what happened to every row. */
export async function importContacts(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const file = form.get("file");
  const read: DecodedCsv | { error: string } = file instanceof File && file.size > 0 ? await readCsvFile(file) : { text: text(form, "csv") };
  if ("error" in read) return { error: read.error };
  const csv = read.text;
  if (!csv) return { error: "Choose a CSV file." };
  const tags = tagsOf(text(form, "tags"));
  const tooLong = longTag(tags);
  if (tooLong) return { error: tooLong };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/import", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      csv,
      tags,
      notice_version: optional(form, "notice_version"),
      data_realm: realm(form),
      default_calling_code: await defaultCallingCode(client, org),
    },
  });
  if (result.error) return problemState(result.error, undefined, IMPORT_LABELS);
  revalidatePath(root(org, brand));
  const lines = importLines(result.data);
  return { ok: lines.ok, details: [...(read.note ? [read.note] : []), ...lines.details] };
}

/** Puts an address on the organization's suppression list: nothing is sent to it again. */
export async function suppressAddress(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const channel = text(form, "channel") === "whatsapp" ? "whatsapp" : "email";
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/suppressions", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { channel, address: text(form, "address"), note: text(form, "note"), default_calling_code: await defaultCallingCode(client, org) },
  });
  if (result.error) return contactProblem(result.error, SUPPRESS_LABELS);
  revalidatePath(root(org, brand));
  return { ok: result.data.added ? "Added. Nothing will be sent to it again." : "It was on the list already." };
}

/**
 * Takes an address off the do-not-contact list with a note of proof (a customer who sent
 * STOP by mistake). Consent is unchanged: marketing waits until they agree again.
 */
export async function liftSuppression(
  org: string,
  brand: string,
  suppression: string,
  channel: "email" | "whatsapp",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/suppressions/{suppression_id}/lift", {
    params: { path: { org_id: org, brand_id: brand, suppression_id: suppression } },
    body: { note: text(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  // The lifted entry leaves the list, taking its form along, so the page says it above the
  // list (LIFTED_LINE): consent is unchanged, and this is the one place that says so.
  redirect(`${root(org, brand)}?lifted=${channel}#suppressions`);
}

/** Records a consent event: an opt-in with how we know, or an opt-out (which also suppresses). */
export async function recordConsent(
  org: string,
  brand: string,
  contact: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const channel = text(form, "channel") === "whatsapp" ? "whatsapp" : "email";
  // Nothing is chosen for them: a stop ends all marketing to them, so it is never recorded by default.
  const chosen = text(form, "status");
  if (chosen !== "opted_in" && chosen !== "opted_out") return { error: "Choose whether they agreed or asked to stop." };
  const status = chosen;
  if (status === "opted_in" && !optional(form, "notice_version")) {
    return { error: "An agreement needs the notice they saw (its version, such as 2026-12)." };
  }
  const client = await api(`${root(org, brand)}/${contact}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/{contact_id}/consent", {
    params: { path: { org_id: org, brand_id: brand, contact_id: contact } },
    body: {
      channel,
      status,
      method: method(form),
      evidence: text(form, "evidence"),
      notice_version: optional(form, "notice_version"),
    },
  });
  if (result.error) return problemState(result.error, undefined, CONSENT_LABELS);
  revalidatePath(`${root(org, brand)}/${contact}`);
  return { ok: consentLine(status, result.data.channels[channel]) };
}

/**
 * Adds and removes tags on many contacts at once: the ones ticked on the page, or everyone
 * the list's search and filters cover (the page sends those along as hidden fields).
 */
export async function retagContacts(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  // One box and Add or Remove; separate add and remove boxes work too.
  const named = tagsOf(text(form, "tags"));
  const removing = text(form, "op") === "remove";
  const add = [...tagsOf(text(form, "add")), ...(removing ? [] : named)];
  const remove = [...tagsOf(text(form, "remove")), ...(removing ? named : [])];
  if (!add.length && !remove.length) return { error: "Type a tag name first." };
  const tooLong = longTag([...add, ...remove]);
  if (tooLong) return { error: tooLong };
  const everyone = text(form, "scope") === "all";
  const ids = form.getAll("ids").filter((v): v is string => typeof v === "string" && v.length > 0);
  if (!everyone && !ids.length) return { error: "Tick the contacts to change, or choose everyone who matches." };
  const filter = apiFilter(
    filterOf({ q: text(form, "q"), tag: text(form, "tag"), reach: text(form, "reach"), data: text(form, "data") }),
  );
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/tags", {
    params: { path: { org_id: org, brand_id: brand } },
    body: everyone ? { matching: filter, add, remove } : { contact_ids: ids, add, remove },
  });
  if (result.error) return problemState(result.error, undefined, RETAG_LABELS);
  revalidatePath(root(org, brand));
  return { ok: retagLine(result.data, removing && !add.length) };
}

const EDIT_LABELS: FieldLabels = { name: "Name", tags: "Tags" };

/** Fixes a contact's name and tags (their addresses never change: add another contact). */
export async function updateContact(
  org: string,
  brand: string,
  contact: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const tags = tagsOf(text(form, "tags"));
  const tooLong = longTag(tags);
  if (tooLong) return { error: tooLong };
  const client = await api(`${root(org, brand)}/${contact}`);
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/{contact_id}", {
    params: { path: { org_id: org, brand_id: brand, contact_id: contact } },
    // An empty name clears it; the contact is then shown by their address.
    body: { name: text(form, "name"), tags },
  });
  if (result.error) return problemState(result.error, undefined, EDIT_LABELS);
  revalidatePath(`${root(org, brand)}/${contact}`);
  revalidatePath(root(org, brand));
  return { ok: "Saved." };
}
