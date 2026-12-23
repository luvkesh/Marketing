"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

/** Asks the provider to move the business to a plan (Plan & usage). Nothing changes until
 * they set it up: paying online is not built yet. */
export async function askForPlan(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/plan`;
  const plan = text(form, "plan");
  if (!plan) return { error: "Choose a plan." };
  const billing = text(form, "billing") === "yearly" ? "yearly" : "monthly";
  const client = await api(root);
  const { error } = await client.PUT("/api/v1/orgs/{org_id}/plan/request", {
    params: { path: { org_id: org } },
    body: { plan, billing, note: text(form, "note") || null },
  });
  if (error !== undefined) return problemState(error);
  revalidatePath(root);
  // Back to the page without ?choose: the request's banner says what was sent.
  redirect(`${root}#change-plan`);
}

/** Takes back the open request. */
export async function withdrawPlanRequest(
  org: string,
  brand: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const root = `/o/${org}/b/${brand}/plan`;
  const client = await api(root);
  const { error } = await client.DELETE("/api/v1/orgs/{org_id}/plan/request", {
    params: { path: { org_id: org } },
  });
  if (error !== undefined) return problemState(error);
  revalidatePath(root);
  // Without ?choose, so a plan chosen earlier does not open its form again.
  redirect(`${root}#change-plan`);
}
