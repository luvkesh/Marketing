"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

/** The emergency stop: pauses the whole organization after MFA step-up. */
export async function stopEverything(org: string, _prev: FormState, form: FormData): Promise<FormState> {
  const reason = text(form, "reason");
  if (reason.length < 3) return { error: "Say what is going wrong." };
  const path = `/o/${org}/stop`;
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/governance/pauses/break-glass", {
    params: { path: { org_id: org } },
    body: { reason, pause_platform: form.get("pause_platform") === "on" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}`, "layout");
  redirect(`${path}?stopped=1`);
}
