"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { tagsOf } from "@/lib/contacts";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { withOffset } from "@/lib/publishing";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/email`;

// Codes other modules share, said here for email.
const EMAIL_MESSAGES: Record<string, string> = {
  adaptation_not_approved: "Only an approved email can be sent.",
  qa_not_passed: "The email's latest checks have not passed.",
  realm_mismatch: "A simulated provider sends to sample contacts only, and a live provider never does.",
  not_cancellable: "This campaign has already finished, so there is nothing to cancel. The page now shows where it stands.",
  same_subject: "The second subject line is the same as the email's own. Write a different one to test.",
  send_time_too_soon: "Pick a time at least 10 minutes from now, or leave the time empty to send now.",
  send_time_too_late: "Pick a time within the next 60 days.",
  not_testable: "Tests go before the campaign is sent. This one has started going out.",
  no_second_subject: "This campaign has one subject line.",
  too_many_tests: "You can send yourself 5 tests of a campaign a day. Try again tomorrow.",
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
      subject_b: optional(form, "subject_b"),
    },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.id}`);
}

/**
 * Asks to send, now or at the time chosen (in the brand's time zone): the recipients are
 * chosen now and the Action Gateway decides once for the campaign. The key is made when
 * the page is shown, so sending the form twice asks once.
 */
export async function sendCampaign(
  org: string,
  brand: string,
  campaign: string,
  key: string,
  timeZone: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  // A slip must not email the whole list: the tick says the person means it (t5-8).
  if (form.get("confirm") !== "on") return { error: "Tick the box to say you mean to email them." };
  const local = text(form, "send_local");
  const sendAt = local ? withOffset(local, timeZone) : null;
  if (local && !sendAt) return { error: "Pick a day and a time, or leave the time empty to send now." };
  const client = await api(`${root(org, brand)}/${campaign}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/send", {
    params: { path: { org_id: org, brand_id: brand, campaign_id: campaign } },
    body: { idempotency_key: key, send_at: sendAt },
  });
  if (result.error) return problem(result.error);
  revalidatePath(`${root(org, brand)}/${campaign}`);
  const row = result.data;
  // The send card goes once the campaign leaves draft, so the page says what happened (?done=).
  // A refusal shows as the campaign's reason at the top of the page.
  if (row.status === "failed") redirect(`${root(org, brand)}/${campaign}`);
  const done = row.status === "awaiting_approval" ? "approval" : row.send_at ? "scheduled" : "queued";
  redirect(`${root(org, brand)}/${campaign}?done=${done}`);
}

/** Sends one copy to the person asking, at their own sign-in address. */
export async function sendTest(
  org: string,
  brand: string,
  campaign: string,
  key: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${campaign}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/test-sends", {
    params: { path: { org_id: org, brand_id: brand, campaign_id: campaign } },
    body: { idempotency_key: key, variant: text(form, "variant") === "b" ? "b" : "a" },
  });
  if (result.error) return problem(result.error);
  revalidatePath(`${root(org, brand)}/${campaign}`);
  if (result.data.status === "failed") return { error: result.data.reason ?? "Your rules did not allow this test." };
  if (result.data.status === "awaiting_approval") return { ok: "Waiting for approval: it is sent once someone approves it." };
  return { ok: "On its way to your inbox. It usually arrives within a minute." };
}

export async function cancelCampaign(
  org: string,
  brand: string,
  campaign: string,
  draft: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${campaign}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/cancel", {
    params: { path: { org_id: org, brand_id: brand, campaign_id: campaign } },
  });
  // Refused or not, the page reloads: a refusal usually means the campaign moved on.
  revalidatePath(`${root(org, brand)}/${campaign}`);
  revalidatePath(root(org, brand));
  if (result.error) {
    // The cancel card goes with the reload once the campaign has finished, so the page says
    // it instead of a form that is no longer there (?done=finished).
    if (isProblem(result.error) && result.error.code === "not_cancellable") {
      redirect(`${root(org, brand)}/${campaign}?done=finished`);
    }
    return problem(result.error);
  }
  redirect(`${root(org, brand)}/${campaign}?done=${draft ? "discarded" : "cancelled"}`);
}
