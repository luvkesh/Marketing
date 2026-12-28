"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";
import { morningPayload } from "@/lib/scheduled-tasks";

const page = (org: string, brand: string) => `/o/${org}/b/${brand}/daily`;

/** Turns on the signed-in person's own morning email of The Daily Grow. */
export async function emailMeTheDailyGrow(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const made = morningPayload(form);
  if ("error" in made) return { error: made.error };
  const client = await api(page(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", {
    params: { path: { org_id: org, brand_id: brand } },
    body: made.body,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(page(org, brand));
  redirect(`${page(org, brand)}?email=on#by-email`);
}
