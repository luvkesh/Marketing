"use server";

import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { zoneFor } from "@/lib/countries";
import { type FormState, problemState } from "@/lib/form";

/** Adds a brand to the organization, then opens the guided setup for it (as for a new business). */
export async function addBrand(_prev: FormState, formData: FormData): Promise<FormState> {
  const org = String(formData.get("org") ?? "");
  const name = String(formData.get("name") ?? "").trim();
  if (!name) return { error: "Give the brand a name." };
  const language = String(formData.get("default_language") ?? "") || "en-IN";
  const client = await api(`/o/${org}/brands/new`);
  // The business's first brand's zone (the page sends it); with no brand to copy from, the
  // main zone of the country the business works from, not India's.
  let timezone = String(formData.get("timezone") ?? "");
  if (!timezone) {
    const business = await client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } });
    if (!business.data) return problemState(business.error, "The brand could not be added. Try again.");
    timezone = zoneFor(business.data.country);
  }
  const result = await client.POST("/api/v1/orgs/{org_id}/brands", {
    params: { path: { org_id: org } },
    body: { name, timezone, default_language: language },
  });
  if (!result.data) return problemState(result.error, "The brand could not be added. Try again.");
  redirect(`/o/${org}/b/${result.data.id}/setup`);
}
