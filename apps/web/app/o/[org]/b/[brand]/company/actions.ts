"use server";

import type { Schemas } from "@mos/api-client";
import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { changedMeanwhile, expectedVersion } from "@/lib/edit-conflict";
import { type FormState, csv, lines, optional, problemState } from "@/lib/form";

type Profile = Schemas["CompanyProfileContent"];
type BusinessModel = NonNullable<Profile["business_models"]>[number];

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/company`;

export async function saveProfile(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const params = { params: { path: { org_id: org, brand_id: brand } } };
  const current = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", params);
  const previous = current.data?.content;
  const content: Profile = {
    // Fields this form does not edit are carried over unchanged.
    seasonality: previous?.seasonality ?? [],
    existing_marketing_assets: previous?.existing_marketing_assets ?? [],
    legal_identity: optional(form, "legal_identity"),
    industry: optional(form, "industry"),
    business_category: optional(form, "business_category"),
    business_models: form.getAll("business_models").map(String) as BusinessModel[],
    products_and_services_summary: optional(form, "products_and_services_summary"),
    languages: csv(form, "languages"),
    sales_channels: csv(form, "sales_channels"),
    unique_selling_propositions: lines(form, "unique_selling_propositions"),
    strengths: lines(form, "strengths"),
    weaknesses: lines(form, "weaknesses"),
    business_objectives_summary: optional(form, "business_objectives_summary"),
    marketing_history: optional(form, "marketing_history"),
    marketing_budget_summary: optional(form, "marketing_budget_summary"),
  };
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", {
    params: { ...params.params, query: { expected_version: expectedVersion(form) } },
    body: content,
  });
  if (result.error) {
    const conflict = changedMeanwhile(result.error, "profile");
    return conflict ? { error: conflict } : problemState(result.error);
  }
  revalidatePath(path(org, brand));
  return {
    ok:
      result.data.version === current.data?.version
        ? "No changes to save."
        : `Saved as version ${result.data.version}.`,
  };
}

export async function restoreVersion(
  org: string,
  brand: string,
  version: number,
  _prev: FormState,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/profile/versions/{version}/restore",
    { params: { path: { org_id: org, brand_id: brand, version } } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  return { ok: `Version ${version} restored as version ${result.data.version}.` };
}
