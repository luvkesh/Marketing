"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { platformLabel, syncSummary } from "@/lib/integrations";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/integrations`;

export async function connectAccount(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      platform: text(form, "platform"),
      display_name: text(form, "display_name"),
      account_ref: text(form, "account_ref"),
    },
  });
  revalidatePath(base(org, brand));
  if (result.error) return problemState(result.error);
  const verb = result.response.status === 201 ? "connected" : "was already connected";
  return { ok: `${platformLabel(result.data.platform)} account "${result.data.display_name}" ${verb}.` };
}

export async function revokeAccount(org: string, brand: string, account: string, _prev: FormState): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/{account_id}/revoke", {
    params: { path: { org_id: org, brand_id: brand, account_id: account } },
    body: {},
  });
  revalidatePath(base(org, brand));
  if (result.error) return problemState(result.error);
  return { ok: "Disconnected. Its numbers stay in measurement with their history." };
}

export async function syncAccount(
  org: string,
  brand: string,
  account: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/{account_id}/sync", {
    params: { path: { org_id: org, brand_id: brand, account_id: account } },
    body: {
      resource: text(form, "resource"),
      window_start: text(form, "window_start"),
      window_end: text(form, "window_end"),
    },
  });
  // An expired sign-in changes the account's status even though the sync failed.
  revalidatePath(base(org, brand));
  if (result.error) return problemState(result.error);
  return { ok: syncSummary(result.data) };
}
