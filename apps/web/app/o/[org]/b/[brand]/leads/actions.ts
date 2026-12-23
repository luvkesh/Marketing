"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, text } from "@/lib/form";
import { STALE_PAGE, keyFor, replayed, sentProblem } from "@/lib/idempotency";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/leads`;

export async function sendToCrm(
  org: string,
  brand: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  // Made when the page was shown, so pressing again sends the leads once.
  const key = keyFor("crm", pageKey);
  if (!key) return STALE_PAGE;
  const account = text(form, "account");
  if (!account) return { error: "Pick the CRM to send to." };
  const score = Number(text(form, "min_score") || "30");
  if (!Number.isInteger(score) || score < 0 || score > 100) return { error: "The lowest score is a whole number from 0 to 100." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/crm-syncs", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { integration_account_id: account, min_score: score, idempotency_key: key },
  });
  if (result.error) return sentProblem(result.error);
  revalidatePath(root(org, brand));
  if (replayed(result)) return { ok: "Already sent from this page, so the leads were not sent again. Refresh the page to see it." };
  return { ok: `Sending ${result.data.records} ${result.data.records === 1 ? "lead" : "leads"} to your CRM.` };
}
