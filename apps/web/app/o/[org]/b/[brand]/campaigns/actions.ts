"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { campaignFields } from "@/lib/campaigns";
import { type FormState, optional, problemState } from "@/lib/form";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/campaigns`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function createCampaign(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", {
    params: { path: path(org, brand) },
    body: campaignFields(form),
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Campaign "${result.data.name}" added.` };
}

export async function editCampaign(
  org: string,
  brand: string,
  campaign: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}", {
    params: { path: { ...path(org, brand), campaign_id: campaign } },
    body: campaignFields(form),
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Saved." };
}

const MOVED = {
  active: "Started.",
  on_hold: "On hold.",
  completed: "Completed.",
  cancelled: "Cancelled.",
} as const;

export async function moveCampaign(
  org: string,
  brand: string,
  campaign: string,
  to: keyof typeof MOVED,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}/status", {
    params: { path: { ...path(org, brand), campaign_id: campaign } },
    body: { status: to, reason: optional(form, "reason") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: MOVED[to] };
}
