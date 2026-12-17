"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { JOURNEY_STAGES, buildDefinition } from "@/lib/audiences";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { oneOf } from "@/lib/objectives";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/audiences`;

function body(form: FormData) {
  const stage = text(form, "journey_stage");
  return {
    name: text(form, "name"),
    description: optional(form, "description"),
    journey_stage: stage ? oneOf(stage, JOURNEY_STAGES, "awareness") : null,
    definition: buildDefinition((key) => text(form, key)),
  };
}

export async function createAudience(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences", {
    params: { path: { org_id: org, brand_id: brand } },
    body: body(form),
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Customer group "${result.data.name}" saved.` };
}

export async function updateAudience(
  org: string,
  brand: string,
  audience: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences/{audience_id}", {
    params: { path: { org_id: org, brand_id: brand, audience_id: audience } },
    body: body(form),
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Saved." };
}

export async function deleteAudience(org: string, brand: string, audience: string, _prev: FormState): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences/{audience_id}", {
    params: { path: { org_id: org, brand_id: brand, audience_id: audience } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Deleted." };
}
