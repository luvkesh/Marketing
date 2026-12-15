"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/whatsapp`;

// Codes other modules share, said here for templates.
const TEMPLATE_MESSAGES: Record<string, string> = {
  adaptation_not_approved: "Only an approved broadcast can become a template.",
  qa_not_passed: "The broadcast's newest QA has not passed.",
  realm_mismatch: "Content made on sample data goes only to a simulated WhatsApp account.",
  account_not_connected: "The WhatsApp account is not connected. Reconnect it under Integrations.",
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
