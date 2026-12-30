"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";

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
): Promise<{ url: string } | { error: string }> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/exports/{export_id}/download", {
    params: { path: { org_id: org, export_id: exportId } },
  });
  if (result.error) return { error: problemState(result.error).error ?? "That did not work. Try again." };
  // The browser opens the link itself: a redirect from here left the button on
  // "Preparing…" once the file had downloaded, because the page never changed.
  return { url: result.data.url };
}

/** Pauses everything now and deletes the organization's data after 30 days. Needs the
 * organization's name typed and a recent second factor. */
export async function scheduleDeletion(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const confirm = text(form, "confirm_name");
  if (!confirm) return { error: "Type the organization's name to confirm." };
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/deletion", {
    params: { path: { org_id: org } },
    body: { confirm_name: confirm, reason: optional(form, "reason") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  redirect(`${path(org, brand)}?done=deletion_scheduled`);
}

/** Keeps the organization. The pause stays until someone releases it. */
export async function cancelDeletion(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/deletion/cancel", { params: { path: { org_id: org } } });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  redirect(`${path(org, brand)}?done=deletion_cancelled`);
}

/** A short-lived link to an erased customer's proof copy (owners only; the API asks for a
 * recent second step and records the download). */
export async function downloadErasureCopy(
  org: string,
  brand: string,
  erasureId: string,
): Promise<{ url: string } | { error: string }> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/customer-erasures/{erasure_id}/copy", {
    params: { path: { org_id: org, brand_id: brand, erasure_id: erasureId } },
  });
  if (result.error) return { error: problemState(result.error).error ?? "That did not work. Try again." };
  return { url: result.data.url };
}
