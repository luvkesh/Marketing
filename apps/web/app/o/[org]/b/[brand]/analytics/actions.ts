"use server";

import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { creditingContext } from "@/lib/kpi-names";
import { modelOf } from "@/lib/sales";

const REALMS = ["live", "demo"] as const;

async function store(org: string, brand: string, form: FormData): Promise<{ id?: string; state?: FormState }> {
  // Said here in plain words; the API would only answer that some fields are not valid.
  if (text(form, "period_end") < text(form, "period_start")) {
    return { state: { error: "The period must end on or after its first day." } };
  }
  const client = await api(`/o/${org}/b/${brand}/analytics`);
  const realm = text(form, "realm");
  const kpi = text(form, "kpi");
  // Only a number built on credited sales takes how sales are credited; 30 days as on Money.
  const days = Number(text(form, "attribution_days") || "30");
  if (!Number.isInteger(days) || days < 1 || days > 90) {
    return { state: { error: "Count visits from 1 to 90 days before each order." } };
  }
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/calculations", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      kpi,
      period_start: text(form, "period_start"),
      period_end: text(form, "period_end"),
      channel: optional(form, "channel"),
      data_source_id: optional(form, "data_source_id"),
      realm: REALMS.find((r) => r === realm) ?? "live",
      context: creditingContext(kpi, modelOf(text(form, "attribution_model")), days),
    },
  });
  if (result.error) return { state: problemState(result.error) };
  if (!result.data.calculation_id) return { state: { error: "The value was calculated but not stored. Try again." } };
  return { id: result.data.calculation_id };
}

export async function calculate(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const { id, state } = await store(org, brand, form);
  if (!id) return state ?? {};
  // Lands on the result, not the top of the page (the form sits far below it on a phone).
  redirect(`/o/${org}/b/${brand}/analytics?${viewSearch(form, { calculation: id }).toString()}#result`);
}

/** Stores one point of a trend as a calculation and opens it, keeping the trend in view. */
export async function inspectPoint(
  org: string,
  brand: string,
  trend: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const { id, state } = await store(org, brand, form);
  if (!id) return state ?? {};
  const search = new URLSearchParams(trend);
  search.set("calculation", id);
  redirect(`/o/${org}/b/${brand}/analytics?${search.toString()}`);
}

/** The Results view the form came from (`sample`, `days`), kept on the page it opens next. */
function viewSearch(form: FormData, extra: Record<string, string>): URLSearchParams {
  const search = new URLSearchParams(extra);
  if (form.get("sample") === "1") search.set("sample", "1");
  const days = form.get("days");
  if (typeof days === "string" && /^\d{1,3}$/.test(days)) search.set("days", days);
  return search;
}
