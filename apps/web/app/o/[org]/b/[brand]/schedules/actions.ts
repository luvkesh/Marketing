"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { DEFAULT_PAUSE_REASON, scheduleInWords, taskPayload, updatePayload } from "@/lib/scheduled-tasks";

const brandBase = (org: string, brand: string) => `/o/${org}/b/${brand}`;
const page = (org: string, brand: string) => `${brandBase(org, brand)}/schedules`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });
const taskPath = (org: string, brand: string, task: string) => ({ ...path(org, brand), task_id: task });

/** Tasks and the reports they save show on two pages (and the top bar's pause state on all). */
const refresh = (org: string, brand: string) => revalidatePath(brandBase(org, brand), "layout");

export async function createTask(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const parsed = taskPayload(form);
  if ("error" in parsed) return { error: parsed.error };
  const client = await api(page(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", {
    params: { path: path(org, brand) },
    body: parsed.body,
  });
  if (result.error) return problemState(result.error);
  refresh(org, brand);
  return { ok: `Scheduled: “${result.data.title}” runs ${scheduleInWords(result.data.schedule, result.data.timezone)}.` };
}

export async function updateTask(
  org: string,
  brand: string,
  task: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const parsed = updatePayload(form);
  if ("error" in parsed) return { error: parsed.error };
  const client = await api(page(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks/{task_id}", {
    params: { path: taskPath(org, brand, task) },
    body: parsed.body,
  });
  if (result.error) return problemState(result.error);
  refresh(org, brand);
  return { ok: `Saved: “${result.data.title}” runs ${scheduleInWords(result.data.schedule, result.data.timezone)}.` };
}

export async function pauseTask(
  org: string,
  brand: string,
  task: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(page(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks/{task_id}/pause", {
    params: { path: taskPath(org, brand, task) },
    body: { reason: text(form, "reason").slice(0, 300) || DEFAULT_PAUSE_REASON },
  });
  if (result.error) return problemState(result.error);
  refresh(org, brand);
  // The card says it at once ("Paused, so it does not run on its schedule"): no second sentence.
  return {};
}

export async function resumeTask(org: string, brand: string, task: string): Promise<FormState> {
  const client = await api(page(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks/{task_id}/resume", {
    params: { path: taskPath(org, brand, task) },
  });
  if (result.error) return problemState(result.error);
  refresh(org, brand);
  return { ok: `Resumed. It runs ${scheduleInWords(result.data.schedule, result.data.timezone)}.` };
}

export async function runTask(org: string, brand: string, task: string): Promise<FormState> {
  const client = await api(page(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks/{task_id}/run", {
    params: { path: taskPath(org, brand, task) },
  });
  if (result.error) return problemState(result.error);
  refresh(org, brand);
  // What the run did shows once, under "Last run" on the card; this line only says it ran.
  // A run that was skipped or failed is still recorded; say so plainly rather than as success.
  if (result.data.status === "succeeded") return { ok: "Done. What it did is under Last run." };
  if (result.data.status === "pending") return { ok: "Running. Its result shows under Last run." };
  return { error: "It did not run this time. Why is under Last run." };
}

export async function removeTask(org: string, brand: string, task: string): Promise<FormState> {
  const client = await api(page(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks/{task_id}", {
    params: { path: taskPath(org, brand, task) },
  });
  if (result.error) return problemState(result.error);
  refresh(org, brand);
  return { ok: "Removed. It will not run again; its past runs and reports stay." };
}
