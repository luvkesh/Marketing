"use server";

import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";

const REALMS = ["live", "demo"] as const;

export async function calculate(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const path = `/o/${org}/b/${brand}/analytics`;
  const client = await api(path);
  const realm = text(form, "realm");
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/calculations", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      kpi: text(form, "kpi"),
      period_start: text(form, "period_start"),
      period_end: text(form, "period_end"),
      channel: optional(form, "channel"),
      data_source_id: optional(form, "data_source_id"),
      realm: REALMS.find((r) => r === realm) ?? "live",
    },
  });
  if (result.error) return problemState(result.error);
  if (!result.data.calculation_id) return { error: "The value was calculated but not stored. Try again." };
  redirect(`${path}?calculation=${result.data.calculation_id}`);
}
