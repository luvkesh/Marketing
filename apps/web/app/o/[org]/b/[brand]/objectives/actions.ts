"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { CATEGORIES, CONSTRAINT_KINDS, oneOf } from "@/lib/objectives";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/objectives`;

export async function createObjective(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      name: text(form, "name"),
      category: oneOf(text(form, "category"), CATEGORIES, "other"),
      description: optional(form, "description"),
      status: "active",
      priority: Number(text(form, "priority") || 3),
      timeframe_start: text(form, "timeframe_start"),
      timeframe_end: text(form, "timeframe_end"),
      constraints: text(form, "constraint")
        ? [
            {
              kind: oneOf(text(form, "constraint_kind"), CONSTRAINT_KINDS, "other"),
              description: text(form, "constraint"),
            },
          ]
        : [],
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Objective "${result.data.name}" created.` };
}

export async function saveWeights(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const raw: Record<string, number> = {};
  for (const [key, value] of form.entries()) {
    if (key.startsWith("w:")) raw[key.slice(2)] = Number(value);
  }
  const client = await api(base(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/objective-weights", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { raw_weights: raw },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Saved as version ${result.data.version}.` };
}

export async function saveTarget(
  org: string,
  brand: string,
  objective: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const baselineUnavailable = optional(form, "baseline_unavailable_reason");
  const client = await api(`${base(org, brand)}/${objective}`);
  const result = await client.PUT(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/objectives/{objective_id}/targets",
    {
      params: { path: { org_id: org, brand_id: brand, objective_id: objective } },
      body: {
        kpi_key: text(form, "kpi_key"),
        is_primary: form.get("is_primary") === "on",
        baseline_value: baselineUnavailable ? null : optional(form, "baseline_value"),
        baseline_unavailable_reason: baselineUnavailable,
        target_value: text(form, "target_value"),
        floor_value: optional(form, "floor_value"),
        currency: optional(form, "currency")?.toUpperCase() ?? null,
      },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/${objective}`);
  return { ok: `Target for ${result.data.kpi_key} saved.` };
}
