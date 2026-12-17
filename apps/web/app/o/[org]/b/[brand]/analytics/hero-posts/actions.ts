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
  const found = result.data.filter((p) => p.candidate).length;
  return { ok: found === 1 ? "Checked. 1 post is doing much better than usual." : `Checked. ${found} posts are doing much better than usual.` };
}
