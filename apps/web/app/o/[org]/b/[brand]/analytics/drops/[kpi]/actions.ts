"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";

/** A person has looked at an unusual day: it is acknowledged and leaves the list of drops. */
export async function lookedAt(
  org: string,
  brand: string,
  anomaly: string,
  path: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/anomalies/{anomaly_id}/acknowledge", {
    params: { path: { org_id: org, brand_id: brand, anomaly_id: anomaly } },
    body: {},
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  return { ok: "Marked as looked at." };
}
