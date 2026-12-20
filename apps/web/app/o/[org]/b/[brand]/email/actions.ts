"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { tagsOf } from "@/lib/contacts";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { count } from "@/lib/numbers";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/email`;

// Codes other modules share, said here for email.
const EMAIL_MESSAGES: Record<string, string> = {
  adaptation_not_approved: "Only an approved email can be sent.",
  qa_not_passed: "The email's latest checks have not passed.",
  realm_mismatch: "A simulated provider sends to sample contacts only, and a live provider never does.",
  not_cancellable: "Only a campaign on its way can be cancelled.",
};

function problem(error: unknown): FormState {
  const state = problemState(error);
  const code = isProblem(error) ? error.code : "";
  return EMAIL_MESSAGES[code] ? { ...state, error: EMAIL_MESSAGES[code] } : state;
}

/** Writes a draft campaign: an approved email, the sender and the audience. */
export async function createCampaign(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      name: text(form, "name"),
      adaptation_id: text(form, "adaptation_id"),
      account_id: text(form, "account_id"),
      from_local: text(form, "from_local").toLowerCase(),
      from_name: optional(form, "from_name"),
      reply_to: optional(form, "reply_to"),
      audience_tags: tagsOf(text(form, "audience_tags")),
    },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.id}`);
}

/**
 * Asks to send: the recipients are chosen now and the Action Gateway decides once for the
 * campaign. The key is made when the page is shown, so sending the form twice asks once.
 */
export async function sendCampaign(
  org: string,
  brand: string,
  campaign: string,
  key: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${campaign}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/send", {
    params: { path: { org_id: org, brand_id: brand, campaign_id: campaign } },
    body: { idempotency_key: key },
  });
  if (result.error) return problem(result.error);
  revalidatePath(`${root(org, brand)}/${campaign}`);
  const row = result.data;
  if (row.status === "failed") return { error: row.reason ?? "Your rules, AI permissions or pause settings did not allow this send." };
  if (row.status === "awaiting_approval") return { ok: "Waiting for approval: it is sent once someone approves it." };
  return { ok: `Queued for ${count(row.recipient_count)} recipients. It goes out in batches.` };
}

export async function cancelCampaign(
  org: string,
  brand: string,
  campaign: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${campaign}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/cancel", {
    params: { path: { org_id: org, brand_id: brand, campaign_id: campaign } },
  });
  if (result.error) return problem(result.error);
  revalidatePath(`${root(org, brand)}/${campaign}`);
  return { ok: "Cancelled. Recipients not reached yet are skipped." };
}
