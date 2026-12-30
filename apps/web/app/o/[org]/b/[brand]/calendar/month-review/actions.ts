"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { selfApproveTicked } from "@/lib/approvals";
import { type FormState, problemState } from "@/lib/form";
import { approvedMessage } from "@/lib/month-review";

/**
 * Approves the posts ticked, one post (`only`), or every ready post of the month (`whole`):
 * each post's brief, main version and post, with the same rules as approving each alone.
 */
export async function approvePosts(
  org: string,
  brand: string,
  month: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const only = form.get("only");
  const whole = form.get("whole") === "month";
  const ids = typeof only === "string" && only ? [only] : [...new Set(form.getAll("post").map(String).filter(Boolean))];
  if (!whole && ids.length === 0) return { error: "Tick at least one post, or approve the whole month." };
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/calendar/month-review/${month}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts/approve", {
    params: { path: { org_id: org, brand_id: brand } },
    body: whole
      ? { month, post_ids: [], self_approve: selfApproveTicked(form) }
      : { post_ids: ids, month: null, self_approve: selfApproveTicked(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base, "layout");
  const { approved, left_out } = result.data;
  return {
    ok: approvedMessage(approved.length, left_out.length),
    details: left_out.map((x) => x.reason),
  };
}
