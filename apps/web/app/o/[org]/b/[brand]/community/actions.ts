"use server";

import { revalidatePath } from "next/cache";

import type { components } from "@mos/api-client";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";

type Decision = components["schemas"]["CommentDecisionIn"];

/** A person's call on a comment: its status, and its category and note if given. */
export async function decideComment(
  org: string,
  brand: string,
  comment: string,
  status: Decision["status"],
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/community`;
  const category = text(form, "category");
  const client = await api(root);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/comments/{comment_id}/decision", {
    params: { path: { org_id: org, brand_id: brand, comment_id: comment } },
    body: {
      status,
      category: (category || null) as Decision["category"],
      note: optional(form, "note"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root);
  revalidatePath(`/o/${org}/b/${brand}/home`);
  return { ok: "Saved." };
}
