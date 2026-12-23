"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";

/** Saves a previewed level. Raising needs the acknowledgement box and MFA step-up. */
export async function saveLevel(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const raises = text(form, "raises") === "1";
  if (raises && form.get("acknowledge") !== "on") {
    return { error: "Tick the box to confirm you have read what this unlocks." };
  }
  const reason = text(form, "reason");
  if (reason.length < 3) return { error: "Say why the level changes." };
  const path = `/o/${org}/b/${brand}/autonomy`;
  const client = await api(path);
  const level = Number(text(form, "level"));
  const result = await client.PUT("/api/v1/orgs/{org_id}/governance/autonomy", {
    params: { path: { org_id: org } },
    body: {
      level,
      brand_id: optional(form, "brand_id"),
      department: optional(form, "department"),
      channel: optional(form, "channel"),
      action_type: optional(form, "action_type"),
      reason,
      preview_hash: raises ? text(form, "preview_hash") : null,
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  redirect(`${path}?saved=${result.data.setting.level}&changed=${result.data.changed ? 1 : 0}`);
}

/**
 * Takes one choice away, so its work follows the broader setting again. When that raises a
 * level it needs the box ticked and MFA step-up, as a raise does.
 */
export async function removeLevel(
  org: string,
  brand: string,
  setting: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const raises = text(form, "raises") === "1";
  if (raises && form.get("acknowledge") !== "on") {
    return { error: "Tick the box to confirm you have read what this unlocks." };
  }
  const path = `/o/${org}/b/${brand}/autonomy`;
  const client = await api(path);
  const result = await client.POST("/api/v1/orgs/{org_id}/governance/autonomy/{setting_id}/remove", {
    params: { path: { org_id: org, setting_id: setting } },
    body: { reason: optional(form, "reason"), preview_hash: raises ? text(form, "preview_hash") : null },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  redirect(`${path}?removed=1`);
}
