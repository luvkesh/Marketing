"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, lines, optional, problemState, text } from "@/lib/form";
import { monthLabel, monthStart } from "@/lib/monthly-plans";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/calendar`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function askForPlan(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const month = monthStart(text(form, "month"));
  if (!month) return { error: "Choose a month." };
  const wanted = Number(text(form, "entries_wanted") || "20");
  if (!Number.isInteger(wanted) || wanted < 1 || wanted > 60) return { error: "Ask for 1 to 60 entries." };
  const constraints = lines(form, "constraints");
  if (constraints.length > 30) return { error: "Give at most 30 rules, one per line." };
  const long = constraints.findIndex((c) => c.length > 300);
  if (long >= 0) return { error: `Rule ${long + 1} is too long: keep each rule to 300 characters.` };
  const client = await api(`${base(org, brand)}/plans`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/monthly-plans", {
    params: { path: path(org, brand) },
    body: { month, entries_wanted: wanted, constraints },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: `Asked the AI planner for ${monthLabel(result.data.month)}. The plan appears below when it is drafted.` };
}

export async function decidePlan(
  org: string,
  brand: string,
  plan: string,
  approve: boolean,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/plans/${plan}`);
  const route = approve
    ? "/api/v1/orgs/{org_id}/brands/{brand_id}/monthly-plans/{plan_id}/approve"
    : "/api/v1/orgs/{org_id}/brands/{brand_id}/monthly-plans/{plan_id}/reject";
  const result = await client.POST(route, {
    params: { path: { ...path(org, brand), plan_id: plan } },
    body: { note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: approve ? "Approved: the entries are on the calendar in your name." : "Rejected." };
}
