"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";

/** Scores the brand's verified posts again, as of today (backlog 7.3.2). */
export async function refreshHeroPosts(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const path = `/o/${org}/b/${brand}/analytics/hero-posts`;
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/hero-posts/refresh", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  // No post scored: say why, as the empty list under the button does.
  if (result.data.length === 0) {
    return { ok: "Checked. No posts could be compared yet: it needs at least 20 posts on a channel and format." };
  }
  const found = result.data.filter((p) => p.candidate).length;
  return { ok: found === 1 ? "Checked. 1 post is doing much better than usual." : `Checked. ${found} posts are doing much better than usual.` };
}

/**
 * Reuse what worked: plans a new post like one that went out, a week from today, and drafts
 * its brief from the old one. Nothing is published; the draft is reviewed like any other.
 */
export async function makePostAgain(org: string, brand: string, publication: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const path = `/o/${org}/b/${brand}/analytics/hero-posts`;
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/reuse", {
    params: { path: { org_id: org, brand_id: brand, publication_id: publication } },
    body: {},
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  revalidatePath(`/o/${org}/b/${brand}/calendar`);
  const left = result.data.left_out;
  return { ok: left.length ? `Planned, with a draft brief ready to edit. Left out: ${left.join(" ")}` : "Planned, with a draft brief ready to edit." };
}
