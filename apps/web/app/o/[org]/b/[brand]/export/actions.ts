"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/export`;

/** Everything the organization holds leaves the system, so the API asks for MFA step-up. */
export async function requestExport(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/exports", { params: { path: { org_id: org } } });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}?done=queued`);
}

/** Each download is a fresh link that works for five minutes, and is recorded. */
export async function downloadExport(
  org: string,
  brand: string,
  exportId: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/exports/{export_id}/download", {
    params: { path: { org_id: org, export_id: exportId } },
  });
  if (result.error) return problemState(result.error);
  redirect(result.data.url);
}
