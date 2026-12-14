"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import type { components } from "@mos/api-client";

import { copyOf } from "@/lib/adaptation";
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

// Fields left out of master content (claims, call to action) come from the brief.
type NewMaster = components["schemas"]["MasterContentIn"];

export async function writeMaster(
  org: string,
  brand: string,
  brief: string,
  basedOn: string | null,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content", {
    params: { path: path(org, brand) },
    body: {
      brief_id: brief,
      based_on_id: basedOn,
      concept: text(form, "concept"),
      headline: text(form, "headline"),
      core_message: text(form, "core_message"),
      body: text(form, "body"),
      claim_ids: form.getAll("claim_ids").map(String),
      cta: optional(form, "cta"),
    } as NewMaster,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  redirect(`${root(org, brand)}/content/${result.data.id}`);
}

export async function askCopywriter(org: string, brand: string, brief: string): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/content-productions", {
    params: { path: path(org, brand) },
    body: { brief_id: brief },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "The copywriter is writing. Its version appears here once it passes the checks." };
}

type Move = "draft" | "in_qa" | "approved" | "rejected";
const MOVED: Record<Move, string> = {
  draft: "Back to draft.",
  in_qa: "Sent to QA.",
  approved: "Approved.",
  rejected: "Rejected.",
};

export async function moveMaster(
  org: string,
  brand: string,
  master: string,
  status: Move,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content/{master_id}/status", {
    params: { path: { ...path(org, brand), master_id: master } },
    body: { status, note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: MOVED[status] };
}

type NewAdaptation = components["schemas"]["AdaptationIn"];

export async function writeAdaptation(
  org: string,
  brand: string,
  master: string,
  basedOn: string | null,
  channel: string,
  format: string,
  fields: string[],
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", {
    params: { path: path(org, brand) },
    body: {
      master_content_id: master,
      based_on_id: basedOn,
      channel,
      format,
      mode: text(form, "mode"),
      copy: copyOf(fields, (f) => String(form.get(`copy.${f}`) ?? "")),
      asset_version_ids: form.getAll("asset_version_ids").map(String),
    } as NewAdaptation,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  redirect(`${root(org, brand)}/adaptations/${result.data.id}`);
}

export async function moveAdaptation(
  org: string,
  brand: string,
  adaptation: string,
  status: Move,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/status", {
    params: { path: { ...path(org, brand), adaptation_id: adaptation } },
    body: { status, note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: MOVED[status] };
}
