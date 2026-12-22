"use server";

import type { Schemas } from "@mos/api-client";
import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";
import type { SeriesPreview } from "@/lib/post-series";

const page = (org: string, brand: string) => `/o/${org}/b/${brand}/campaigns/creator`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export type CampaignSeriesIn = Schemas["CampaignSeriesIn"];
export type FollowUpIn = Schemas["PostSeriesFollowUpIn"];
export type PreviewState = FormState & { preview?: SeriesPreview };
export type MadeState = FormState & {
  campaignId?: string;
  posts?: number;
  leftOut?: string[];
  /** What else changed (the campaign's end day moved), said as its own sentence. */
  notes?: string[];
};

/** The days, topics and notes the posts would get. Plans nothing. */
export async function previewSeries(org: string, brand: string, body: CampaignSeriesIn): Promise<PreviewState> {
  const client = await api(page(org, brand));
  const r = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaign-series/preview", {
    params: { path: path(org, brand) },
    body,
  });
  return r.error ? problemState(r.error) : { preview: r.data };
}

export async function createSeries(org: string, brand: string, body: CampaignSeriesIn): Promise<MadeState> {
  const client = await api(page(org, brand));
  const r = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaign-series", {
    params: { path: path(org, brand) },
    body,
  });
  if (r.error) return problemState(r.error);
  revalidatePath(`/o/${org}/b/${brand}/campaigns`);
  revalidatePath(`/o/${org}/b/${brand}/calendar`);
  return {
    ok: `“${r.data.campaign.name}” is planned.`,
    campaignId: r.data.campaign.id,
    posts: r.data.posts_planned,
    leftOut: r.data.left_out,
    notes: r.data.notes,
  };
}

export async function previewFollowUp(org: string, brand: string, campaign: string, body: FollowUpIn): Promise<PreviewState> {
  const client = await api(page(org, brand));
  const r = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}/series/preview", {
    params: { path: { ...path(org, brand), campaign_id: campaign } },
    body,
  });
  return r.error ? problemState(r.error) : { preview: r.data };
}

export async function addFollowUp(org: string, brand: string, campaign: string, body: FollowUpIn): Promise<MadeState> {
  const client = await api(page(org, brand));
  const r = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}/series", {
    params: { path: { ...path(org, brand), campaign_id: campaign } },
    body,
  });
  if (r.error) return problemState(r.error);
  revalidatePath(`/o/${org}/b/${brand}/campaigns`);
  revalidatePath(`/o/${org}/b/${brand}/calendar`);
  return {
    ok: `Added to “${r.data.campaign.name}”.`,
    campaignId: r.data.campaign.id,
    posts: r.data.posts_planned,
    leftOut: r.data.left_out,
    notes: r.data.notes,
  };
}
