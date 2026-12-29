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
import type { InboxKind } from "@/lib/inbox";

/** The inbox only reads; these call each item's own routes, so a reply still goes out through
 * the Action Gateway as the person who wrote it, exactly as from Reviews or Comments & messages. */

function refresh(org: string, brand: string, kind: InboxKind): void {
  const base = `/o/${org}/b/${brand}`;
  revalidatePath(`${base}/inbox`);
  revalidatePath(`${base}/home`);
  revalidatePath(
    kind === "review"
      ? `${base}/reviews`
      : kind === "thread"
        ? `${base}/conversations`
        : `${base}/community`,
  );
}

const QUEUED =
  "Queued: it goes out as you once your rules allow it, and shows Sent once the platform confirms it.";

/** A person's reply to a comment, WhatsApp message or review. */
export async function replyFromInbox(
  org: string,
  brand: string,
  kind: InboxKind,
  id: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const reply = text(form, "text");
  if (!reply) return { error: "Write the reply first." };
  // Made when the page was shown, so pressing again sends the reply once.
  const key = keyFor(kind === "review" ? "review-reply" : "reply", pageKey);
  if (!key) return STALE_PAGE;
  const client = await api(`/o/${org}/b/${brand}/inbox`);
  const result =
    kind === "review"
      ? await client.POST(
          "/api/v1/orgs/{org_id}/brands/{brand_id}/reviews/{review_id}/replies",
          {
            params: { path: { org_id: org, brand_id: brand, review_id: id } },
            body: { text: reply, idempotency_key: key },
          },
        )
      : kind === "thread"
        ? null
        : await client.POST(
            "/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/replies",
            {
              params: {
                path: { org_id: org, brand_id: brand, comment_id: id },
              },
              body: { text: reply, idempotency_key: key },
            },
          );
  if (result === null)
    return {
      error:
        "Draft a thread reply in Community threads: a teammate approves it there.",
    };
  if (result.error) return sentProblem(result.error);
  refresh(org, brand, kind);
  return { ok: replayed(result) ? ALREADY_SENT : QUEUED };
}

/** Set an item aside: it leaves the inbox and can be brought back from its own page. */
export async function dismissFromInbox(
  org: string,
  brand: string,
  kind: InboxKind,
  id: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`/o/${org}/b/${brand}/inbox`);
  const body = { status: "dismissed" as const };
  const result =
    kind === "review"
      ? await client.POST(
          "/api/v1/orgs/{org_id}/brands/{brand_id}/reviews/{review_id}/decision",
          {
            params: { path: { org_id: org, brand_id: brand, review_id: id } },
            body,
          },
        )
      : kind === "thread"
        ? await client.POST(
            "/api/v1/orgs/{org_id}/brands/{brand_id}/community-threads/{thread_id}/status",
            {
              params: { path: { org_id: org, brand_id: brand, thread_id: id } },
              body,
            },
          )
        : await client.POST(
            "/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/decision",
            {
              params: {
                path: { org_id: org, brand_id: brand, comment_id: id },
              },
              body: { ...body, category: null, note: null },
            },
          );
  if (result.error) return problemState(result.error);
  refresh(org, brand, kind);
  return { ok: "Set aside." };
}

/** Send a comment or message to a person (it moves to the top as Needs a person). */
export async function escalateFromInbox(
  org: string,
  brand: string,
  id: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`/o/${org}/b/${brand}/inbox`);
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/decision",
    {
      params: { path: { org_id: org, brand_id: brand, comment_id: id } },
      body: { status: "escalated", category: null, note: null },
    },
  );
  if (result.error) return problemState(result.error);
  refresh(org, brand, "comment");
  return { ok: "Sent to a person." };
}

/** Take an Instagram or Messenger chat over (First Hello stays out of it, and its replies
 * there that have not gone never go) or hand it back to First Hello. */
export async function takeOverChat(
  org: string,
  brand: string,
  id: string,
  takenOver: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`/o/${org}/b/${brand}/inbox`);
  const result = await client.PUT(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/inbox/chats/{comment_id}/take-over",
    {
      params: { path: { org_id: org, brand_id: brand, comment_id: id } },
      body: { taken_over: takenOver },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}/inbox/chats/${id}`);
  return {
    ok: takenOver
      ? "You have this chat: First Hello stays out of it until you hand it back."
      : "Handed back: First Hello answers new messages here again.",
  };
}

/** Erase the words and name of the customer who wrote this message, at their request. It
 * cannot be undone; the API asks for a recent sign-in with a second step. */
export async function eraseCustomer(
  org: string,
  brand: string,
  id: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  if (text(form, "confirm") !== "erase")
    return { error: 'Type "erase" to confirm: it cannot be undone.' };
  const client = await api(`/o/${org}/b/${brand}/inbox`);
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/customer/erase",
    {
      params: { path: { org_id: org, brand_id: brand, comment_id: id } },
      body: { confirm: "erase" },
    },
  );
  if (result.error) return problemState(result.error);
  const base = `/o/${org}/b/${brand}`;
  revalidatePath(`${base}/inbox`);
  revalidatePath(`${base}/inbox/chats/${id}`);
  revalidatePath(`${base}/community`);
  return {
    ok: `Erased: ${result.data.messages} messages, ${result.data.replies} replies and ${result.data.leads} leads. Replies that had not gone were stopped.`,
  };
}
