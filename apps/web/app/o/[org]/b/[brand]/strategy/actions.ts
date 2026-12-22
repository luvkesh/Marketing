"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { SELF_APPROVED_NOTE, selfApproveTicked } from "@/lib/approvals";
import { ticked } from "@/lib/opportunities";
import { pillarRowsOf, pillarsFromRows, type StrategyStatus } from "@/lib/strategy";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/strategy`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function createStrategy(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const parsed = pillarsFromRows(pillarRowsOf(form));
  if ("error" in parsed) return { error: parsed.error };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/strategies", {
    params: { path: path(org, brand) },
    body: {
      period_start: text(form, "period_start"),
      period_end: text(form, "period_end"),
      title: text(form, "title"),
      summary: text(form, "summary"),
      pillars: parsed.pillars,
      objective_ids: ticked(form, "objective"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Draft "${result.data.title}" saved as version ${result.data.version}.` };
}

export async function editStrategy(
  org: string,
  brand: string,
  strategy: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const parsed = pillarsFromRows(pillarRowsOf(form));
  if ("error" in parsed) return { error: parsed.error };
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/strategies/{strategy_id}", {
    params: { path: { ...path(org, brand), strategy_id: strategy } },
    body: {
      title: text(form, "title"),
      summary: text(form, "summary"),
      pillars: parsed.pillars,
      objective_ids: ticked(form, "objective"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Draft saved." };
}

const MOVED: Record<Exclude<StrategyStatus, "superseded">, string> = {
  draft: "Back to draft.",
  in_review: "Sent for review.",
  approved: "Approved. It is now the strategy for this period.",
};

export async function moveStrategy(
  org: string,
  brand: string,
  strategy: string,
  to: Exclude<StrategyStatus, "superseded">,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/strategies/{strategy_id}/status", {
    params: { path: { ...path(org, brand), strategy_id: strategy } },
    body: { status: to, note: optional(form, "note"), self_approve: to === "approved" && selfApproveTicked(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: result.data.self_approved ? `${MOVED[to]} ${SELF_APPROVED_NOTE}` : MOVED[to] };
}

/** The next version of a period, starting from this one's content. */
export async function nextVersion(org: string, brand: string, strategy: string, _prev: FormState): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/strategies/copy", {
    params: { path: path(org, brand) },
    body: { from_id: strategy },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Version ${result.data.version} started as a draft.` };
}
