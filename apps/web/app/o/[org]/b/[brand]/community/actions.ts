"use server";

import { randomUUID } from "node:crypto";

import { revalidatePath } from "next/cache";

import type { components } from "@mos/api-client";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";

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
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const reply = text(form, "text");
  if (!reply) return { error: "Write the reply first." };
  const client = await api(root);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/replies", {
    params: { path: { org_id: org, brand_id: brand, comment_id: comment } },
    body: { text: reply, idempotency_key: `reply-${randomUUID()}` },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: "Queued: it goes out through the Action Gateway as you, and shows Sent once the platform returns it." };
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
  return { ok: "Asked: the suggestions appear on the comments when the agent has read them." };
}
