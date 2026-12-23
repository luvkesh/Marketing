"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { tagsOf } from "@/lib/contacts";
import { type FormState, problemState, text } from "@/lib/form";
import { outcomeOf } from "@/lib/whatsapp-broadcasts";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/whatsapp`;

// Codes other modules share, said here for templates.
const TEMPLATE_MESSAGES: Record<string, string> = {
  adaptation_not_approved: "Only an approved broadcast can become a template.",
  qa_not_passed: "The broadcast's newest checks have not passed.",
  realm_mismatch: "Content made on sample data goes only to a simulated WhatsApp account.",
  account_not_connected: "The WhatsApp account is not connected. Reconnect it under Connected accounts.",
  template_exists: "The account has a template with this name in this language. Choose another name.",
  invalid_name: "A template name is lower-case letters, digits and _.",
  invalid_language: "Choose a language such as en, en_US or hi.",
  not_a_broadcast: "Only a WhatsApp broadcast becomes a template.",
  not_whatsapp: "That account does not send WhatsApp messages.",
  variables_not_built: "Write the text whole: templates with {{ }} variables are not built yet.",
  media_not_built: "Templates with an image, video or document header are not built yet: use a text header.",
  content_incomplete: "The broadcast needs its text.",
};

function problem(error: unknown): FormState {
  const state = problemState(error);
  const code = isProblem(error) ? error.code : "";
  return TEMPLATE_MESSAGES[code] ? { ...state, error: TEMPLATE_MESSAGES[code] } : state;
}

/** Makes the template from approved content and asks the gateway to submit it. */
export async function submitTemplate(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const category = text(form, "category") === "UTILITY" ? "UTILITY" : "MARKETING";
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-templates", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      account_id: text(form, "account_id"),
      adaptation_id: text(form, "adaptation_id"),
      name: text(form, "name"),
      language: text(form, "language"),
      category,
    },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.id}`);
}

const broadcastsRoot = (org: string, brand: string) => `${root(org, brand)}/broadcasts`;

// Codes the broadcast routes give, said for an owner.
const BROADCAST_MESSAGES: Record<string, string> = {
  template_not_ours: "Only a template made here from approved content is broadcast.",
  template_not_approved: "Only a template Meta approved is sent.",
  category_not_sent: "Only marketing and utility templates are broadcast.",
  template_changed: "Meta moved the template to another category, which is priced otherwise: write the broadcast again.",
  account_not_connected: "The WhatsApp account is not connected. Reconnect it under Connected accounts.",
  no_recipients: "Nobody in this audience agrees to WhatsApp messages now.",
  too_many_recipients: "A broadcast goes to at most 100,000 people.",
  already_sent: "This broadcast was already sent.",
  not_cancellable: "This broadcast has already finished, so there is nothing to cancel. The page now shows where it stands.",
};

function broadcastProblem(error: unknown): FormState {
  const state = problemState(error);
  const code = isProblem(error) ? error.code : "";
  return BROADCAST_MESSAGES[code] ? { ...state, error: BROADCAST_MESSAGES[code] } : state;
}

/** Writes a draft broadcast: an approved template and the audience. */
export async function createBroadcast(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  // The browser's "required" lets a name of only spaces through; the API would answer in field codes.
  if (!text(form, "name")) return { error: "Give the broadcast a name." };
  const client = await api(broadcastsRoot(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-broadcasts", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      name: text(form, "name"),
      template_id: text(form, "template_id"),
      audience_tags: tagsOf(text(form, "audience_tags")),
    },
  });
  if (result.error) return broadcastProblem(result.error);
  revalidatePath(broadcastsRoot(org, brand));
  redirect(`${broadcastsRoot(org, brand)}/${result.data.id}`);
}

/**
 * Asks to send: the recipients are chosen now, the most it can cost is held in the budgets
 * and the Action Gateway decides once. The key is made when the page is shown, so sending
 * the form twice asks once.
 */
export async function sendBroadcast(
  org: string,
  brand: string,
  broadcast: string,
  key: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const here = `${broadcastsRoot(org, brand)}/${broadcast}`;
  const client = await api(here);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}/send", {
    params: { path: { org_id: org, brand_id: brand, broadcast_id: broadcast } },
    body: { idempotency_key: key },
  });
  if (result.error) return broadcastProblem(result.error);
  revalidatePath(here);
  const outcome = outcomeOf(result.data);
  return outcome.tone === "danger" ? { error: outcome.text } : { ok: outcome.text };
}

export async function cancelBroadcast(
  org: string,
  brand: string,
  broadcast: string,
  draft: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const here = `${broadcastsRoot(org, brand)}/${broadcast}`;
  const client = await api(here);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}/cancel", {
    params: { path: { org_id: org, brand_id: brand, broadcast_id: broadcast } },
  });
  // Refused or not, the page reloads: a refusal usually means the broadcast moved on. The
  // cancel card goes with it, so the page itself says what happened (?done=).
  revalidatePath(here);
  revalidatePath(broadcastsRoot(org, brand));
  if (result.error) {
    if (isProblem(result.error) && result.error.code === "not_cancellable") redirect(`${here}?done=finished`);
    return broadcastProblem(result.error);
  }
  redirect(`${here}?done=${draft ? "discarded" : "cancelled"}`);
}
