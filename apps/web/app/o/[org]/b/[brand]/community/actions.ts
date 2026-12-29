"use server";

import { revalidatePath } from "next/cache";

import type { components } from "@mos/api-client";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { ALREADY_SENT, STALE_PAGE, keyFor, replayed, sentProblem } from "@/lib/idempotency";

type Decision = components["schemas"]["CommentDecisionIn"];

/** A person's call on a comment: its status, and its category and note if given. */
export async function decideComment(
  org: string,
  brand: string,
  comment: string,
  status: Decision["status"],
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const category = text(form, "category");
  const client = await api(root);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/decision", {
    params: { path: { org_id: org, brand_id: brand, comment_id: comment } },
    body: {
      status,
      category: (category || null) as Decision["category"],
      note: optional(form, "note"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  revalidatePath(`/o/${org}/b/${brand}/home`);
  return { ok: "Saved." };
}

/** A person's reply: queued here, sent by the reply workflow through the Action Gateway. */
export async function replyToComment(
  org: string,
  brand: string,
  comment: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const reply = text(form, "text");
  if (!reply) return { error: "Write the reply first." };
  // Made when the page was shown, so pressing again sends the reply once.
  const key = keyFor("reply", pageKey);
  if (!key) return STALE_PAGE;
  const client = await api(root);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/replies", {
    params: { path: { org_id: org, brand_id: brand, comment_id: comment } },
    body: { text: reply, idempotency_key: key },
  });
  if (result.error) return sentProblem(result.error);
  revalidatePath(root);
  if (replayed(result)) return { ok: ALREADY_SENT };
  return { ok: "Queued: it goes out as you once your rules allow it, and shows Sent once the platform confirms it." };
}

/** Ask the community manager to sort the new comments and suggest replies; nothing is sent. */
export async function askForTriage(
  org: string,
  brand: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const client = await api(root);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/comment-triages", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: "Asked: the suggestions appear on the comments once the AI has read them." };
}

/** Turn the WhatsApp sales assistant on or off. What it may send without a person is the
 * brand's AI permission for WhatsApp replies, never this switch. */
export async function setSalesAssistant(
  org: string,
  brand: string,
  enabled: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const client = await api(root);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-assistant", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { enabled },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: enabled ? "The sales assistant is on." : "The sales assistant is off." };
}

/** Turn First Hello (instant replies to comments) on or off. What it may send without a
 * person is the brand's AI permission for comment replies on each channel, never this switch. */
export async function setFirstHello(
  org: string,
  brand: string,
  enabled: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const client = await api(root);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/first-hello/{kind}", {
    params: { path: { org_id: org, brand_id: brand, kind: "comments" } },
    body: { enabled },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: enabled ? "First Hello is on." : "First Hello is off." };
}

/** One platform's comments or private messages for First Hello: on or off. */
export async function setFirstHelloSwitch(
  org: string,
  brand: string,
  platform: "instagram" | "facebook",
  kind: "comments" | "messages",
  enabled: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const client = await api(root);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/first-hello/switches/{platform}/{kind}", {
    params: { path: { org_id: org, brand_id: brand, platform, kind } },
    body: { enabled },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: enabled ? "Turned on." : "Turned off." };
}

/** The name the brand gives its assistant; empty goes back to "the automated assistant". */
export async function nameAssistant(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const client = await api(root);
  const name = String(form.get("assistant_name") ?? "").trim();
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/first-hello-assistant-name", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { name: name || null },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: result.data.assistant_name ? `Your assistant is ${result.data.assistant_name}.` : "Your assistant has no name." };
}
