"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type ConversationDetail, MAX_TEXT, type Message, problemSentence, safePage } from "@/lib/assistant";
import { cleanSeen, type Seen } from "@/lib/screen";
import { STEP_UP_CODE } from "@/lib/step-up";

/**
 * The chat's writes, as the signed-in person: send a message (starting the conversation
 * first when there is none yet) and confirm one proposed request. The API decides what the
 * person may do; these only turn its answers into plain sentences.
 */
export type Sent =
  | { ok: true; conversation: ConversationDetail }
  | { ok: false; error: string; conversation: ConversationDetail | null };

export type Confirmed = { ok: true; message: Message } | { ok: false; error: string; code: string | null };

const scope = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

function codeOf(error: unknown, response: Response): string | null {
  // A change that needs the sign-in code answers 401 too, with its own code (lib/step-up.ts).
  if (response.status === 401 && isProblem(error) && error.code === STEP_UP_CODE) return STEP_UP_CODE;
  if (response.status === 401) return "signed_out";
  if (response.status === 404) return "not_found";
  return isProblem(error) ? error.code : null;
}

/** What the person sees, as the API takes it (lib/screen.ts); nothing when not given. */
function screenBody(seen: Seen | null) {
  if (!seen) return {};
  const { screen, recent } = cleanSeen(seen, safePage);
  return { screen, recent_pages: recent };
}

export async function sendMessage(
  org: string,
  brand: string,
  conversationId: string | null,
  text: string,
  page: string | null,
  seen: Seen | null = null,
): Promise<Sent> {
  const body = text.trim();
  if (!body || body.length > MAX_TEXT) {
    return { ok: false, error: problemSentence("validation_failed"), conversation: null };
  }
  const client = await api(`/o/${org}/b/${brand}/ask`);
  let id = conversationId;
  if (!id) {
    const started = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assistant/conversations", {
      params: { path: scope(org, brand) },
      body: {},
    });
    if (!started.data) {
      return { ok: false, error: problemSentence(codeOf(started.error, started.response)), conversation: null };
    }
    id = started.data.id;
  }
  const path = { ...scope(org, brand), conversation_id: id };
  const posted = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/assistant/conversations/{conversation_id}/messages",
    { params: { path }, body: { text: body, page: safePage(page), ...screenBody(seen) } },
  );
  const read = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assistant/conversations/{conversation_id}", {
    params: { path },
  });
  const conversation = read.data ?? null;
  if (!posted.data) {
    return { ok: false, error: problemSentence(codeOf(posted.error, posted.response)), conversation };
  }
  if (!conversation) {
    return { ok: false, error: "Your message was sent, but the conversation could not be read. Open Ask to see it.", conversation };
  }
  return { ok: true, conversation };
}

export async function confirmProposal(org: string, brand: string, messageId: string, index: number): Promise<Confirmed> {
  const client = await api(`/o/${org}/b/${brand}/ask`);
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/assistant/messages/{message_id}/proposals/{index}/confirm",
    { params: { path: { ...scope(org, brand), message_id: messageId, index } } },
  );
  if (!result.data) {
    const code = codeOf(result.error, result.response);
    return { ok: false, error: problemSentence(code), code };
  }
  // What it made shows on other pages (and in the top bar's counts).
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  return { ok: true, message: result.data };
}
