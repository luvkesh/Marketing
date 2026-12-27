"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/creators`;
const list = (value: string) =>
  value
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean);
type Platform = "instagram" | "youtube";

export async function searchCreators(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const keywords = list(text(form, "keywords"));
  if (keywords.length === 0) return { error: "Give at least one topic." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/creators/search", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      platform: (text(form, "platform") || "instagram") as Platform,
      keywords,
      limit: 10,
      realm: form.get("demo") ? "demo" : "live",
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: result.data.length ? `Found ${result.data.length} new creator${result.data.length === 1 ? "" : "s"}.` : "No new creators: the ones found are already on the list." };
}

export async function addCreator(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  if (!text(form, "handle").replace(/^@/, "")) return { error: "Give the creator's handle, for example @goa_trips." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/creators", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      platform: (text(form, "platform") || "instagram") as Platform,
      handle: text(form, "handle"),
      topics: list(text(form, "topics")),
      found_by: "person",
      realm: form.get("demo") ? "demo" : "live",
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Added." };
}

export async function decideCreator(
  org: string,
  brand: string,
  creator: string,
  status: "new" | "shortlisted" | "dismissed",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/creators/{creator_id}/decision", {
    params: { path: { org_id: org, brand_id: brand, creator_id: creator } },
    body: { status },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved." };
}

export async function readCreator(org: string, brand: string, creator: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/creators/{creator_id}/read", {
    params: { path: { org_id: org, brand_id: brand, creator_id: creator } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Counts read again." };
}

export async function draftMessage(org: string, brand: string, creator: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/creators/{creator_id}/outreach", {
    params: { path: { org_id: org, brand_id: brand, creator_id: creator } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Drafted. Edit it, send it from your own account, then mark it sent." };
}

/** Save the text, or mark the message sent (sent by the person, from their own account) or dismissed. */
export async function changeMessage(
  org: string,
  brand: string,
  outreach: string,
  status: "draft" | "sent" | "dismissed" | null,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const message = text(form, "message");
  // The button pressed may set the status ("I sent it", "Discard" beside "Save the message").
  const pressed = text(form, "status");
  if (pressed === "sent" || pressed === "dismissed") status = pressed;
  // An empty box is not "no change": saving or sending it would keep the text the person deleted.
  if (!message && status !== "dismissed") return { error: "Write the message first." };
  const client = await api(root(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/creator-outreach/{outreach_id}", {
    params: { path: { org_id: org, brand_id: brand, outreach_id: outreach } },
    body: { message: message || null, status },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: status === "sent" ? "Marked as sent." : status === "dismissed" ? "Dismissed." : "Saved." };
}
