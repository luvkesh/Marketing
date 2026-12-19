"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { MAX_PAGES } from "@/lib/website";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/research/website`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function readWebsite(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const domain = text(form, "domain");
  if (domain.length < 3) return { error: "Write the website's address." };
  if (form.get("confirm") !== "on") return { error: "Confirm that this is the brand's own website." };
  const pages = Number.parseInt(text(form, "max_pages") || String(MAX_PAGES), 10);
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads", {
    params: { path: path(org, brand) },
    body: {
      domain,
      confirm: true,
      max_pages: Number.isFinite(pages) ? Math.min(Math.max(pages, 1), MAX_PAGES) : MAX_PAGES,
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Reading ${result.data.domain}. Its pages appear here as they are read.` };
}

export async function askForProposals(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const read = text(form, "site_read_id");
  if (!read) return { error: "Pick a read of the website." };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/profile-drafts", {
    params: { path: path(org, brand) },
    body: { site_read_id: read },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Asked the AI brand profiler. Its proposals appear here, then wait on the Brand guidelines page." };
}
