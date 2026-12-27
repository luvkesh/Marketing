"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/trends`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

/** A new trend becomes an opportunity, cited as research, with the person's rating. */
export async function makeOpportunity(
  org: string,
  brand: string,
  trend: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/trends/{trend_id}/opportunity",
    {
      params: { path: { ...path(org, brand), trend_id: trend } },
      body: {
        relevance: text(form, "relevance") || "0.6",
        objective_ids: [],
        audience_segment_ids: [],
      },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Added to your ideas." };
}

/** Plans a blog post on the chosen site for a trend opportunity and drafts its brief. */
export async function makePage(
  org: string,
  brand: string,
  opportunity: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const site = text(form, "site_id");
  if (!site) return { error: "Choose a site." };
  const objective = text(form, "objective_id");
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities/{opportunity_id}/trend-page",
    {
      params: { path: { ...path(org, brand), opportunity_id: opportunity } },
      body: {
        site_id: site,
        objective_id: objective || null,
        kpi_key: "page_clicks",
      },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return {
    ok: "Page planned and its brief drafted. Send the brief for review when it reads right.",
  };
}

/** Does the next step that needs no decision. */
export async function goOn(
  org: string,
  brand: string,
  opportunity: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities/{opportunity_id}/trend-page/proceed",
    { params: { path: { ...path(org, brand), opportunity_id: opportunity } } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Done." };
}

/** Drops a trend from the list, with the reason (an audited research decision). */
export async function dismissTrend(
  org: string,
  brand: string,
  trend: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const reason = text(form, "reason");
  if (!reason) return { error: "Choose why it does not matter." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/trends/{trend_id}/dismiss", {
    params: { path: { ...path(org, brand), trend_id: trend } },
    body: { reason },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Dismissed." };
}
