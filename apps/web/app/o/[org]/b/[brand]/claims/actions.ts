"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { parseEvidence } from "@/lib/claims";
import { type FormState, csv, optional, problemState, text } from "@/lib/form";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/claims`;

function fields(form: FormData) {
  return {
    claim_text: text(form, "claim_text"),
    disclosure: optional(form, "disclosure"),
    evidence: parseEvidence(text(form, "evidence")),
    markets: csv(form, "markets").map((m) => m.toUpperCase()),
    no_evidence_acknowledged: form.get("no_evidence_acknowledged") === "on",
    valid_from: optional(form, "valid_from"),
    valid_to: optional(form, "valid_to"),
  };
}

export async function createClaim(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", {
    params: { path: { org_id: org, brand_id: brand } },
    body: fields(form),
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Statement saved as a draft." };
}

export async function editClaim(
  org: string,
  brand: string,
  claim: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/claims/{claim_id}", {
    params: { path: { org_id: org, brand_id: brand, claim_id: claim } },
    body: fields(form),
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Statement updated." };
}

export async function submitClaim(org: string, brand: string, claim: string, _prev: FormState): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/claims/{claim_id}/submit", {
    params: { path: { org_id: org, brand_id: brand, claim_id: claim } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Sent for approval." };
}

export async function decideClaim(
  org: string,
  brand: string,
  claim: string,
  action: "approve" | "reject" | "retire",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/claims/{claim_id}/decision", {
    params: { path: { org_id: org, brand_id: brand, claim_id: claim } },
    body: { action, note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: action === "approve" ? "Approved." : action === "reject" ? "Rejected." : "Retired." };
}
