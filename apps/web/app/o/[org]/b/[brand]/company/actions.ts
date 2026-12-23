"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { profileFromForm } from "@/lib/company-profile";
import { changedMeanwhile, expectedVersion } from "@/lib/edit-conflict";
import { type FormState, problemState } from "@/lib/form";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/company`;

export async function saveProfile(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const params = { params: { path: { org_id: org, brand_id: brand } } };
  const [current, languages] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", params),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/languages", params),
  ]);
  // Fields this form does not show are carried over unchanged; languages come from
  // Languages and markets, so the two never disagree.
  const content = profileFromForm(current.data?.content, form, languages.data?.languages ?? null);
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
