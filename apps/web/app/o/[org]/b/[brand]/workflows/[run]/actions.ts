"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";

/** Pauses or resumes a run, refusing if it changed since the page showed it. */
export async function holdRun(
  org: string,
  brand: string,
  run: string,
  change: "pause" | "resume",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const path = `/o/${org}/b/${brand}/workflows/${run}`;
  const reason = text(form, "reason");
  if (change === "pause" && reason.length < 3) return { error: "Say why the run is paused." };
  const version = Number(text(form, "version"));
  const expected_version = Number.isInteger(version) && text(form, "version") ? version : null;
  const client = await api(path);
  const params = { path: { org_id: org, brand_id: brand, run_id: run } };
  const result =
    change === "pause"
      ? await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/workflows/{run_id}/pause", {
          params,
          body: { reason, expected_version },
        })
      : await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/workflows/{run_id}/resume", {
          params,
          body: { reason: optional(form, "reason"), expected_version },
        });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  redirect(`${path}?held=${change === "pause" ? "paused" : "resumed"}`);
}
