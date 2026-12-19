"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/alerts`;

export async function markRead(
  org: string,
  brand: string,
  alertId: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/alerts/{alert_id}/read",
    {
      params: { path: { org_id: org, alert_id: alertId } },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}?done=read`);
}

export async function markAllRead(
  org: string,
  brand: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/alerts/read-all", {
    params: { path: { org_id: org } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}?done=all`);
}
