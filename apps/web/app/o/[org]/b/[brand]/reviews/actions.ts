"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import {
  ALREADY_SENT,
  STALE_PAGE,
  keyFor,
  replayed,
  sentProblem,
} from "@/lib/idempotency";

/** A person's reply: queued here, sent by the review reply workflow through the Action Gateway. */
export async function replyToReview(
  org: string,
  brand: string,
  review: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/reviews`;
  const reply = text(form, "text");
  if (!reply) return { error: "Write the reply first." };
  // Made when the page was shown, so pressing again sends the reply once.
  const key = keyFor("review-reply", pageKey);
  if (!key) return STALE_PAGE;
  const client = await api(root);
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/reviews/{review_id}/replies",
    {
      params: { path: { org_id: org, brand_id: brand, review_id: review } },
      body: { text: reply, idempotency_key: key },
    },
  );
  if (result.error) return sentProblem(result.error);
  revalidatePath(root);
  if (replayed(result)) return { ok: ALREADY_SENT };
  return {
    ok: "Queued: it goes out as you once your rules allow it, and shows Sent once the platform confirms it.",
  };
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
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/reviews/{review_id}/decision",
    {
      params: { path: { org_id: org, brand_id: brand, review_id: review } },
      body: { status },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return { ok: "Saved." };
}

/** Turn First Hello on or off for reviews: it answers 4 and 5 star reviews as they arrive. */
export async function setFirstHello(
  org: string,
  brand: string,
  enabled: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/reviews`;
  const client = await api(root);
  const result = await client.PUT(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/first-hello/{kind}",
    {
      params: { path: { org_id: org, brand_id: brand, kind: "reviews" } },
      body: { enabled },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  return {
    ok: enabled
      ? "First Hello is on for reviews."
      : "First Hello is off for reviews.",
  };
}
