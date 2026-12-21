"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { points, rating, risksFrom, risksProblem, type Status, ticked, weightsFrom } from "@/lib/opportunities";
import type { PreviewState } from "@/lib/weights";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/opportunities`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function createOpportunity(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  if (!text(form, "topic")) return { error: "Give the idea a topic." };
  const risks = risksFrom(text(form, "risks"));
  const risky = risksProblem(risks);
  if (risky) return { error: risky };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities", {
    params: { path: path(org, brand) },
    body: {
      topic: text(form, "topic"),
      description: optional(form, "description"),
      risks,
      objective_ids: ticked(form, "objective"),
      audience_segment_ids: ticked(form, "segment"),
      finding_ids: ticked(form, "finding"),
      audience_fit: rating(form, "audience_fit"),
      effort: rating(form, "effort"),
      risk_level: rating(form, "risk_level"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  const score = points(result.data.score.value);
  return { ok: score ? `Added with a score of ${score}.` : "Added. It has no score until more is known." };
}

/** The idea itself as edited: its topic, description, risks and what it is linked to. The
 * ratings stay as they are. Unticking every box removes those links. */
export async function editOpportunity(
  org: string,
  brand: string,
  opportunity: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  if (!text(form, "topic")) return { error: "Give the idea a topic." };
  const risks = risksFrom(text(form, "risks"));
  const risky = risksProblem(risks);
  if (risky) return { error: risky };
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities/{opportunity_id}", {
    params: { path: { ...path(org, brand), opportunity_id: opportunity } },
    body: {
      topic: text(form, "topic"),
      description: optional(form, "description"),
      risks,
      objective_ids: ticked(form, "objective"),
      audience_segment_ids: ticked(form, "segment"),
      finding_ids: ticked(form, "finding"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  const score = points(result.data.score.value);
  return { ok: score ? `Saved. The score is now ${score}.` : "Saved. It has no score until more is known." };
}

/** The ratings a person gives; the links stay as they are. */
export async function rate(
  org: string,
  brand: string,
  opportunity: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities/{opportunity_id}", {
    params: { path: { ...path(org, brand), opportunity_id: opportunity } },
    body: {
      audience_fit: rating(form, "audience_fit"),
      effort: rating(form, "effort"),
      risk_level: rating(form, "risk_level"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Ratings saved and the score updated." };
}

export async function move(
  org: string,
  brand: string,
  opportunity: string,
  to: Status,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities/{opportunity_id}/status",
    {
      params: { path: { ...path(org, brand), opportunity_id: opportunity } },
      body: { status: to, reason: optional(form, "reason") },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Saved." };
}

export async function rescore(org: string, brand: string, _prev: FormState): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities/rescore", {
    params: { path: path(org, brand) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Updated the scores of ${result.data.rescored === 1 ? "1 idea" : `${result.data.rescored} ideas`}.` };
}

export async function saveFactorWeights(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunity-weights", {
    params: { path: path(org, brand) },
    body: { raw: weightsFrom(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  const n = result.data.rescored;
  return { ok: `Saved as version ${result.data.version}; ${n === 1 ? "1 score" : `${n} scores`} changed.` };
}

/** How the open opportunities would rank with these weights. Nothing is saved. */
export async function previewFactorWeights(
  org: string,
  brand: string,
  _prev: PreviewState,
  form: FormData,
): Promise<PreviewState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunity-weights/preview", {
    params: { path: path(org, brand), query: { limit: 20 } },
    body: { raw: weightsFrom(form) },
  });
  if (result.error) return { error: problemState(result.error).error };
  return {
    rows: result.data.opportunities.map((o) => ({
      id: o.id,
      label: o.topic,
      now: points(o.current),
      then: points(o.preview.value),
    })),
  };
}
