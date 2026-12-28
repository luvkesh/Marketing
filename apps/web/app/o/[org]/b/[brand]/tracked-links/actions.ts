"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { isPlacement } from "@/lib/payment-links";
import { cleanAddress } from "@/lib/tracked-links";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/tracked-links`;

/** A new tracked link. It cannot be edited later: a shared address must keep leading to the same place. */
export async function makeTrackedLink(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const name = text(form, "name");
  const placement = text(form, "placement");
  const url = cleanAddress(text(form, "url"));
  const campaign = text(form, "campaign_id");
  const post = text(form, "calendar_entry_id");
  if (!name) return { error: "Give the link a name." };
  if (url === null) return { error: "Give the full address of a web page, such as https://yourshop.in/offers." };
  if (!isPlacement(placement)) return { error: "Choose where you will use it." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/tracked-links", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { name, placement, url, campaign_id: campaign === "" ? null : campaign, calendar_entry_id: post === "" ? null : post, on_bio: form.get("on_bio") === "on" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Link made. Copy its address from the list below." };
}

/** Puts the link on the brand's link page, or takes it off. */
export async function showOnLinkPage(
  org: string,
  brand: string,
  link: string,
  onBio: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/tracked-links/{link_id}/bio", {
    params: { path: { org_id: org, brand_id: brand, link_id: link } },
    body: { on_bio: onBio },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: onBio ? "It is on your link page now." : "Taken off your link page." };
}

/** The link stops sending people on, and leaves the link page. */
export async function archiveTrackedLink(org: string, brand: string, link: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/tracked-links/{link_id}/archive", {
    params: { path: { org_id: org, brand_id: brand, link_id: link } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Archived. Its address no longer leads anywhere." };
}
