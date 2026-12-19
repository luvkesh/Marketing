"use server";

import { randomUUID } from "node:crypto";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

/** A person's reply: queued here, sent by the review reply workflow through the Action Gateway. */
export async function replyToReview(
  org: string,
  brand: string,
  review: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/reviews`;
  const reply = text(form, "text");
  if (!reply) return { error: "Write the reply first." };
  const client = await api(root);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/reviews/{review_id}/replies", {
    params: { path: { org_id: org, brand_id: brand, review_id: review } },
    body: { text: reply, idempotency_key: `review-reply-${randomUUID()}` },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: "Queued: it goes out as you once your rules allow it, and shows Sent once the platform confirms it." };
}

/** Set a review aside, or bring it back. */
export async function decideReview(
  org: string,
  brand: string,
  review: string,
  status: "new" | "dismissed",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/reviews`;
  const client = await api(root);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/reviews/{review_id}/decision", {
    params: { path: { org_id: org, brand_id: brand, review_id: review } },
    body: { status },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: "Saved." };
}
