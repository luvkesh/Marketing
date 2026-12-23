"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { JOURNEY_STAGES, buildDefinition, sensitiveLine } from "@/lib/audiences";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { oneOf } from "@/lib/objectives";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/audiences`;

/** The API's answer for a customer group, in words about customer groups. */
function problem(error: unknown): FormState {
  const state = problemState(error);
  if (!isProblem(error)) return state;
  if (error.code === "conflict") return { error: "You already have a customer group with that name. Choose another name." };
  if (error.code === "sensitive_attribute" && Array.isArray(error.detail)) {
    return { ...state, details: (error.detail as Record<string, unknown>[]).map(sensitiveLine) };
  }
  return state;
}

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
  if (!text(form, "name")) return { error: "Give the group a name." };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences", {
    params: { path: { org_id: org, brand_id: brand } },
    body: body(form),
  });
  if (result.error) return problem(result.error);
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
  if (!text(form, "name")) return { error: "Give the group a name." };
  const client = await api(base(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences/{audience_id}", {
    params: { path: { org_id: org, brand_id: brand, audience_id: audience } },
    body: body(form),
  });
  if (result.error) return problem(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Saved." };
}

export async function deleteAudience(org: string, brand: string, audience: string, _prev: FormState): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences/{audience_id}", {
    params: { path: { org_id: org, brand_id: brand, audience_id: audience } },
  });
  if (result.error) return problem(result.error);
  revalidatePath(base(org, brand));
  // The group's card, and the form that would say so, are gone: the page says it instead.
  redirect(`${base(org, brand)}?done=deleted`);
}
