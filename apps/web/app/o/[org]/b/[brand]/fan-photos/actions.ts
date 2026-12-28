"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import type { FanPhoto, Via } from "@/lib/fan-photos";
import { type FormState, optional, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/fan-photos`;
type Scope = FanPhoto["scope"];

const scopeOf = (form: FormData): Scope =>
  text(form, "scope") === "posts_and_ads" ? "posts_and_ads" : "posts";
const viaOf = (form: FormData): Via => (text(form, "via") || "comment") as Via;

export async function addFanPhoto(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const link = text(form, "post_url");
  if (!link.startsWith("https://"))
    return { error: "Paste the post's link, starting with https://." };
  if (!text(form, "author_handle").replace(/^@/, ""))
    return { error: "Say who posted it, for example @goa_trips." };
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos",
    {
      params: { path: { org_id: org, brand_id: brand } },
      body: {
        post_url: link,
        author_handle: text(form, "author_handle"),
        caption: optional(form, "caption"),
        scope: scopeOf(form),
        realm: form.get("demo") ? "demo" : "live",
      },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Added. Ask them next." };
}

export async function markAsked(
  org: string,
  brand: string,
  id: string,
  scope: Scope,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const request = text(form, "request");
  if (!request) return { error: "Write the message you sent." };
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos/{fan_photo_id}/asked",
    {
      params: { path: { org_id: org, brand_id: brand, fan_photo_id: id } },
      body: { request, via: viaOf(form), scope },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved. When they answer, write it down here." };
}

export async function recordAnswer(
  org: string,
  brand: string,
  id: string,
  yes: boolean,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const words = optional(form, "words");
  if (yes && !words) return { error: "Copy in what they said." };
  if (yes && !form.get("from_owner"))
    return {
      error: "Tick the box: only the person who posted it can say yes.",
    };
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos/{fan_photo_id}/answer",
    {
      params: { path: { org_id: org, brand_id: brand, fan_photo_id: id } },
      body: {
        yes,
        words,
        via: viaOf(form),
        proof_url: optional(form, "proof_url"),
        from_owner: Boolean(form.get("from_owner")),
      },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return {
    ok: yes
      ? "Their yes is on record. Now put the photo in the media library."
      : "Saved: they said no.",
  };
}

export async function keepPhoto(
  org: string,
  brand: string,
  id: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const asset = text(form, "asset_id");
  if (!asset) return { error: "Pick the file that holds their photo." };
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos/{fan_photo_id}/photo",
    {
      params: { path: { org_id: org, brand_id: brand, fan_photo_id: id } },
      body: { asset_id: asset },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Ready to use, with their permission on the file." };
}

export async function markWithdrawn(
  org: string,
  brand: string,
  id: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos/{fan_photo_id}/withdrawn",
    {
      params: { path: { org_id: org, brand_id: brand, fan_photo_id: id } },
      body: {
        words: optional(form, "words"),
        via: viaOf(form),
        proof_url: optional(form, "proof_url"),
      },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return {
    ok: "Stopped. No new post can show it. Take down any post listed below.",
  };
}

export async function setAside(
  org: string,
  brand: string,
  id: string,
  back: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos/{fan_photo_id}/dismiss",
    {
      params: { path: { org_id: org, brand_id: brand, fan_photo_id: id } },
      body: { back },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: back ? "Back on the list." : "Set aside." };
}
