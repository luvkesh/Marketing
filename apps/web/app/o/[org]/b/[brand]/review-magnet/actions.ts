"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/review-magnet`;

const MESSAGES: Record<string, string> = {
  ask_not_allowed: "This message can't ask for reviews yet. Change it in the Studio, approve it again, then try once more.",
  template_not_approved: "Meta has not approved this template yet.",
  template_not_ours: "Pick a template made here from approved creative.",
  adaptation_not_approved: "Only an approved email can be sent.",
  unknown_template: "That template is no longer there. Pick another.",
  unknown_adaptation: "That email is no longer there. Pick another.",
};

function problem(error: unknown): FormState {
  const state = problemState(error);
  if (!isProblem(error)) return state;
  const message = MESSAGES[error.code];
  // Each rule the message broke, in the API's own plain words.
  const details = Array.isArray(error.detail)
    ? (error.detail as { detail?: unknown }[]).map((d) => String(d.detail ?? "")).filter(Boolean)
    : state.details;
  return message ? { ...state, error: message, details } : state;
}

/** Saves how the brand asks for reviews; it is off until turned on again. */
export async function saveAskRule(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const channel = text(form, "channel") === "email" ? "email" : "whatsapp";
  const message =
    channel === "email"
      ? {
          adaptation_id: text(form, "adaptation_id"),
          account_id: text(form, "account_id"),
          from_local: (text(form, "from_local") || "hello").toLowerCase(),
          from_name: optional(form, "from_name"),
        }
      : { template_id: text(form, "template_id") };
  if (channel === "email" && (!message.adaptation_id || !message.account_id)) return { error: "Pick the email and the provider that sends it." };
  if (channel === "whatsapp" && !message.template_id) return { error: "Pick the WhatsApp template." };
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/review-ask-rule", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      channel,
      message,
      review_link: text(form, "review_link"),
      delay_hours: Number(text(form, "delay_hours") || 24),
      gap_days: Number(text(form, "gap_days") || 90),
      quiet_start: `${text(form, "quiet_start") || "21:00"}:00`,
      quiet_end: `${text(form, "quiet_end") || "09:00"}:00`,
    },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved. Turn it on when you're ready." };
}

/** Turns asking on (from now on, every order) or pauses it. */
export async function setAskRuleStatus(
  org: string,
  brand: string,
  status: "active" | "paused",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/review-ask-rule/status", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { status },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  return { ok: status === "active" ? "On. Every customer whose order arrives from now on is asked." : "Paused. Nobody is asked until you turn it on again." };
}
