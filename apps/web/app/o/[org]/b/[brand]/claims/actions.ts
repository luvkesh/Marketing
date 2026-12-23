"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { selfApproveTicked } from "@/lib/approvals";
import { claimProblem, ownClaimMessage, parseEvidence } from "@/lib/claims";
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
  const body = fields(form);
  const wrong = claimProblem(body);
  if (wrong) return { error: wrong };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", {
    params: { path: { org_id: org, brand_id: brand } },
    body,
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
  const body = fields(form);
  const wrong = claimProblem(body);
  if (wrong) return { error: wrong };
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/claims/{claim_id}", {
    params: { path: { org_id: org, brand_id: brand, claim_id: claim } },
    body,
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
  if (result.error) {
    if (isProblem(result.error) && result.error.code === "evidence_required") {
      return { error: "Add evidence, or tick that there is none, before sending it for approval. Use Edit below." };
    }
    return problemState(result.error);
  }
  revalidatePath(base(org, brand));
  // The statement moves on and its Send button goes with it: the page says so instead.
  redirect(`${base(org, brand)}?done=sent`);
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
    body: { action, note: optional(form, "note"), self_approve: action === "approve" && selfApproveTicked(form) },
  });
  if (result.error) {
    const own = isProblem(result.error) ? ownClaimMessage(result.error.code, result.error.detail) : null;
    return own ? { error: own } : problemState(result.error);
  }
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}?done=${action === "approve" ? "approved" : action === "reject" ? "rejected" : "retired"}`);
}
