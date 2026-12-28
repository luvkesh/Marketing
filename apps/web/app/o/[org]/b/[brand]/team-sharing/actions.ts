"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import type { ShareChannel } from "@/lib/team-sharing";
import { cleanAddress } from "@/lib/tracked-links";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/team-sharing`;

/** The person joins or leaves Team Megaphone, for themselves only. */
export async function setJoined(org: string, brand: string, joined: boolean, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/team-sharing/me", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { joined },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: joined ? "You are in. Pick a post below when you feel like sharing one." : "You left Team Megaphone. Links you already shared keep working." };
}

/** Offers one approved post to the team. */
export async function offerPost(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const post = text(form, "adaptation_id");
  const url = cleanAddress(text(form, "url"));
  const title = text(form, "title");
  const message = text(form, "message");
  if (!post) return { error: "Choose an approved post." };
  if (url === null) return { error: "Give the full address of a page on your website, such as https://yourshop.in/offers." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/share-packs", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { adaptation_id: post, url, title: title || null, message: message || null },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Offered to your team. Each person decides whether to share it." };
}

/** Stops offering a post; links already shared keep working. */
export async function closeOffer(org: string, brand: string, pack: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/share-packs/{pack_id}/close", {
    params: { path: { org_id: org, brand_id: brand, pack_id: pack } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "No longer offered. Links already shared keep working." };
}

/** The person's own link for a post, made the first time. */
export async function takeMyLink(org: string, brand: string, pack: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/share-packs/{pack_id}/my-link", {
    params: { path: { org_id: org, brand_id: brand, pack_id: pack } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Your own link is ready. Choose where to share it." };
}

/** Counts that the person opened a share screen (or copied the words). A count only, never a post. */
export async function countShare(org: string, brand: string, pack: string, channel: ShareChannel): Promise<void> {
  const client = await api(root(org, brand));
  await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/share-packs/{pack_id}/taps", {
    params: { path: { org_id: org, brand_id: brand, pack_id: pack } },
    body: { channel },
  });
}
