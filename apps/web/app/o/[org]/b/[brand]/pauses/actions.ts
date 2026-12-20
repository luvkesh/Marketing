"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { channelKey, type PauseScope } from "@/lib/pauses";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/pauses`;

/** Pausing never needs a second factor: stopping work must be quick. */
export async function activatePause(
  org: string,
  brand: string,
  scope: PauseScope,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const reason = text(form, "reason");
  if (reason.length < 3) return { error: "Say why you are pausing." };
  const typed = optional(form, "scope_key");
  // A channel is a lower-case key; phones capitalise the first letter.
  const key = typed && scope === "channel" ? channelKey(typed) : typed;
  if ((scope === "department" || scope === "channel") && !key) {
    return { error: scope === "department" ? "Choose a department." : "Enter a channel, for example instagram." };
  }
  const brandId = scope === "brand" || text(form, "where") === "brand" ? brand : null;
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/governance/pauses", {
    params: { path: { org_id: org } },
    body: {
      scope_type: scope,
      brand_id: scope === "org" ? null : brandId,
      scope_key: scope === "department" || scope === "channel" ? key : null,
      reason,
      pause_platform: form.get("pause_platform") === "on",
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  redirect(`${path(org, brand)}?done=${result.response.status === 201 ? "paused" : "already"}`);
}

/** Releasing lets agents act again, so the API asks for MFA step-up. */
export async function releasePause(
  org: string,
  brand: string,
  pause: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/governance/pauses/{pause_id}/release", {
    params: { path: { org_id: org, pause_id: pause } },
    body: { reason: optional(form, "reason") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  redirect(`${path(org, brand)}?done=released`);
}
