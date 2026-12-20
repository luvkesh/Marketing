"use server";

import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";

/** Adds a brand to the organization, then opens the guided setup for it (as for a new business). */
export async function addBrand(_prev: FormState, formData: FormData): Promise<FormState> {
  const org = String(formData.get("org") ?? "");
  const name = String(formData.get("name") ?? "").trim();
  if (!name) return { error: "Give the brand a name." };
  // The API's own defaults (India time, English) when the business has no brand to copy from.
  const timezone = String(formData.get("timezone") ?? "") || "Asia/Kolkata";
  const language = String(formData.get("default_language") ?? "") || "en-IN";
  const client = await api(`/o/${org}/brands/new`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands", {
    params: { path: { org_id: org } },
    body: { name, timezone, default_language: language },
  });
  if (!result.data) return problemState(result.error, "The brand could not be added. Try again.");
  redirect(`/o/${org}/b/${result.data.id}/setup`);
}
