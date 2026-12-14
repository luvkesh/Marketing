"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import type { components } from "@mos/api-client";

import { api } from "@/lib/api";
import { type FormState, lines, optional, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/studio`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

// Fields left out of a new brief come from the calendar entry or the version it is based
// on; the generated type marks defaulted fields as required.
type NewBrief = components["schemas"]["BriefIn"];

/** The editable fields a brief form sends; claims are ticked boxes named claim_ids. */
function briefFields(form: FormData) {
  return {
    key_messages: lines(form, "key_messages"),
    claim_ids: form.getAll("claim_ids").map(String),
    cta: optional(form, "cta"),
    due_on: optional(form, "due_on"),
    notes: optional(form, "notes"),
  };
}

export async function startBrief(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const entry = text(form, "calendar_entry_id");
  if (!entry) return { error: "Choose a calendar entry." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", {
    params: { path: path(org, brand) },
    body: { calendar_entry_id: entry, ...briefFields(form) } as NewBrief,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/briefs/${result.data.id}`);
}

export async function newBriefVersion(org: string, brand: string, entry: string, basedOn: string): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", {
    params: { path: path(org, brand) },
    body: { calendar_entry_id: entry, based_on_id: basedOn } as NewBrief,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/briefs/${result.data.id}`);
}

export async function editBrief(
  org: string,
  brand: string,
  brief: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}", {
    params: { path: { ...path(org, brand), brief_id: brief } },
    body: { topic: text(form, "topic"), ...briefFields(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Brief saved." };
}

export async function moveBrief(
  org: string,
  brand: string,
  brief: string,
  status: "draft" | "in_review" | "approved" | "rejected",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}/status", {
    params: { path: { ...path(org, brand), brief_id: brief } },
    body: { status, note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  const done = { draft: "Back to draft.", in_review: "Sent for review.", approved: "Approved.", rejected: "Rejected." };
  return { ok: done[status] };
}
