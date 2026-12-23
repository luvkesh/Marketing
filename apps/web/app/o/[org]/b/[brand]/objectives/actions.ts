"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { changedMeanwhile } from "@/lib/edit-conflict";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { CATEGORIES, CONSTRAINT_KINDS, OBJECTIVE_STATUSES, oneOf } from "@/lib/objectives";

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
  return { ok: `Goal "${result.data.name}" added.` };
}

/** The goal as edited: name, dates, status and its limits (a limit left empty is removed). */
export async function saveObjective(
  org: string,
  brand: string,
  objective: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const kinds = form.getAll("constraint_kind").map(String);
  const constraints = form
    .getAll("constraint")
    .map((value, i) => ({ kind: oneOf(kinds[i] ?? "", CONSTRAINT_KINDS, "other"), description: String(value).trim() }))
    .filter((c) => c.description);
  const client = await api(`${base(org, brand)}/${objective}`);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives/{objective_id}", {
    params: { path: { org_id: org, brand_id: brand, objective_id: objective } },
    body: {
      name: text(form, "name"),
      category: oneOf(text(form, "category"), CATEGORIES, "other"),
      description: optional(form, "description"),
      status: oneOf(text(form, "status"), OBJECTIVE_STATUSES, "active"),
      priority: Number(text(form, "priority") || 3),
      timeframe_start: text(form, "timeframe_start"),
      timeframe_end: text(form, "timeframe_end"),
      constraints,
      expected_updated_at: optional(form, "expected_updated_at"),
    },
  });
  if (result.error) {
    const conflict = changedMeanwhile(result.error, "goal");
    return conflict ? { error: conflict } : problemState(result.error);
  }
  revalidatePath(base(org, brand), "layout");
  return { ok: "Goal saved." };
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
  const baseline = optional(form, "baseline_value");
  // Both given: say so, rather than quietly dropping the number that was typed.
  if (baseline && baselineUnavailable) {
    return { error: "Give a starting point or say why there is none, not both." };
  }
  const client = await api(`${base(org, brand)}/${objective}`);
  const result = await client.PUT(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/objectives/{objective_id}/targets",
    {
      params: { path: { org_id: org, brand_id: brand, objective_id: objective } },
      body: {
        kpi_key: text(form, "kpi_key"),
        is_primary: form.get("is_primary") === "on",
        baseline_value: baseline,
        baseline_unavailable_reason: baselineUnavailable,
        target_value: text(form, "target_value"),
        floor_value: optional(form, "floor_value"),
        currency: optional(form, "currency")?.toUpperCase() ?? null,
      },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/${objective}`);
  return { ok: "Target saved." };
}

/** Takes one target off the goal (a mistaken one, say). */
export async function removeTarget(
  org: string,
  brand: string,
  objective: string,
  kpi: string,
  _prev: FormState,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/${objective}`);
  const result = await client.DELETE(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/objectives/{objective_id}/targets/{kpi}",
    { params: { path: { org_id: org, brand_id: brand, objective_id: objective, kpi } } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/${objective}`);
  revalidatePath(base(org, brand));
  return { ok: "Target removed." };
}
