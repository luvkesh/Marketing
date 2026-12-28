"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { MAX_HOOK, WEEK } from "@/lib/radar";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/radar`;
type Platform = "instagram" | "youtube";

export async function watchAccount(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  if (!text(form, "handle").replace(/^@/, "")) return { error: "Give the account's handle, for example @goa_trips." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-accounts", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      platform: (text(form, "platform") || "instagram") as Platform,
      handle: text(form, "handle"),
      realm: form.get("demo") ? "demo" : "live",
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: result.data.read_problem ? result.data.read_problem : "Watching it now. Its videos are read." };
}

export async function watchFromLists(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-accounts/from-lists", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  const n = result.data.length;
  if (n === 0) return { ok: "Nothing new: your creators and competitors are already watched, or you have none yet." };
  return { ok: `Watching ${n} more account${n === 1 ? "" : "s"}. Press "Read again" on each to see its videos.` };
}

export async function readAccount(org: string, brand: string, account: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-accounts/{account_id}/read", {
    params: { path: { org_id: org, brand_id: brand, account_id: account } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: result.data.read_problem ?? "Read again." };
}

export async function pauseAccount(
  org: string,
  brand: string,
  account: string,
  paused: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-accounts/{account_id}/pause", {
    params: { path: { org_id: org, brand_id: brand, account_id: account } },
    body: { paused },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: paused ? "Paused." : "Watching again." };
}

export async function decideSpark(
  org: string,
  brand: string,
  video: string,
  status: "new" | "kept" | "dismissed",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-sparks/{video_id}/decision", {
    params: { path: { org_id: org, brand_id: brand, video_id: video } },
    body: { status },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved." };
}

export async function saveHook(org: string, brand: string, video: string | null, _prev: FormState, form: FormData): Promise<FormState> {
  const line = text(form, "text").replace(/\s+/g, " ").trim();
  if (line.length < 3) return { error: "Write the opening line, at least 3 characters." };
  if (line.length > MAX_HOOK) return { error: `Keep it to ${MAX_HOOK} characters, so it fits the first seconds.` };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-hooks", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { text: line, video_id: video },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved to your opening lines." };
}

export async function deleteHook(org: string, brand: string, hook: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-hooks/{hook_id}", {
    params: { path: { org_id: org, brand_id: brand, hook_id: hook } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Removed." };
}

export async function planWeek(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const hookIds = form.getAll("hook").map(String).filter(Boolean);
  if (hookIds.length === 0) return { error: "Tick at least one opening line." };
  if (hookIds.length > WEEK) return { error: `Tick at most ${WEEK} opening lines, one for each video.` };
  const topic = text(form, "topic");
  if (topic.length < 3) return { error: "Say what the videos are about, for example monsoon trips to Kerala." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-week", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { hook_ids: hookIds, topic, target_seconds: 20 },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  revalidatePath(`/o/${org}/b/${brand}/videos`);
  return { ok: `Your AI director is planning ${result.data.length} videos. They appear in the Video maker in a minute or so.` };
}
