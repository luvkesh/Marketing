"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import type { components } from "@mos/api-client";

import { api } from "@/lib/api";
import { readLine } from "@/lib/conversations";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { ALREADY_SENT, STALE_PAGE, keyFor, replayed, sentProblem } from "@/lib/idempotency";

type SourceIn = components["schemas"]["CommunitySourceIn"];

function root(org: string, brand: string): string {
  return `/o/${org}/b/${brand}/conversations`;
}

/** A person adds a community the brand watches, with its rules as written there. */
export async function addSource(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const path = root(org, brand);
  const [platform, realm] = text(form, "platform").split(":");
  const terms = text(form, "terms")
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/community-sources", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      name: text(form, "name"),
      platform: platform as SourceIn["platform"],
      realm: (realm ?? "live") as SourceIn["realm"],
      place: optional(form, "place"),
      terms,
      rules: {
        links_allowed: form.get("links_allowed") === "on",
        replies_welcome: form.get("replies_welcome") === "on",
        ai_replies_allowed: form.get("ai_replies_allowed") === "on",
        note: optional(form, "note"),
        daily_reply_cap: Number(text(form, "daily_reply_cap") || "3"),
      },
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  return { ok: "Added. Read it now to find threads." };
}

/** Read a community now: threads are kept once and scored from the brand's topics. */
export async function readSource(
  org: string,
  brand: string,
  source: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const path = root(org, brand);
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/community-sources/{source_id}/discover", {
    params: { path: { org_id: org, brand_id: brand, source_id: source } },
    body: { days: 7 },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  const found = result.data;
  // Only threads about the brand's topics are listed, so say how many of them there are.
  const listed = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/community-threads", {
    params: { path: { org_id: org, brand_id: brand }, query: { source_id: source, status: "new", min_relevance: 1 } },
  });
  return { ok: readLine(found, listed.data ? listed.data.length : null) };
}

/** Dismiss a thread the brand has nothing to say in. */
export async function dismissThread(
  org: string,
  brand: string,
  thread: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const path = root(org, brand);
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/community-threads/{thread_id}/status", {
    params: { path: { org_id: org, brand_id: brand, thread_id: thread } },
    body: { status: "dismissed" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  return { ok: "Dismissed." };
}

/** Brings a thread that was set aside (dismissed) back to the new threads. */
export async function restoreThread(
  org: string,
  brand: string,
  thread: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const path = root(org, brand);
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/community-threads/{thread_id}/status", {
    params: { path: { org_id: org, brand_id: brand, thread_id: thread } },
    body: { status: "new" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path, "layout");
  return { ok: "Back with the new threads." };
}

/** A person's draft reply; the checks run as it is saved. */
export async function writeDraft(
  org: string,
  brand: string,
  thread: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const path = root(org, brand);
  const words = text(form, "text");
  if (!words) return { error: "Write the reply first." };
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/community-threads/{thread_id}/drafts", {
    params: { path: { org_id: org, brand_id: brand, thread_id: thread } },
    body: { text: words, claim_ids: [] },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  return result.data.qa_passed
    ? { ok: "Saved. It passed the checks: a teammate can approve it." }
    : { error: "Saved, but it did not pass the checks: see what to fix below." };
}

/** A teammate approves a draft for posting (never their own). */
export async function approveDraft(
  org: string,
  brand: string,
  draft: string,
  pageKey: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  // Made when the page was shown, so pressing again approves once.
  const key = keyFor("approve", pageKey);
  if (!key) return STALE_PAGE;
  const path = root(org, brand);
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/community-drafts/{draft_id}/approve", {
    params: { path: { org_id: org, brand_id: brand, draft_id: draft } },
    body: { idempotency_key: key },
  });
  if (result.error) return sentProblem(result.error);
  revalidatePath(path);
  if (replayed(result)) return { ok: ALREADY_SENT };
  return {
    ok:
      result.data.mode === "api"
        ? "Approved. Post it when you are ready: it goes out as you, after your controls check it."
        : "Approved. Copy it, post it yourself, then paste the link here.",
  };
}

/** Post an approved reply now, through the Action Gateway. */
export async function postReply(
  org: string,
  brand: string,
  reply: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const path = root(org, brand);
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/external-replies/{reply_id}/post", {
    params: { path: { org_id: org, brand_id: brand, reply_id: reply } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  const status = result.data.status;
  // A posted reply moves its thread from New to Answered: show it there, posted.
  if (status === "posted") redirect(`${path}?threads=answered`);
  if (status === "awaiting_approval") return { ok: "Waiting for an approval in Approvals." };
  return { error: result.data.reason ?? `Not posted: ${status}.` };
}

/** A person posted it themselves: record the link. */
export async function recordPosted(
  org: string,
  brand: string,
  reply: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const path = root(org, brand);
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/external-replies/{reply_id}/posted", {
    params: { path: { org_id: org, brand_id: brand, reply_id: reply } },
    body: { url: text(form, "url") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  redirect(`${path}?threads=answered`);
}
