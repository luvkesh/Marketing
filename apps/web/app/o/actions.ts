"use server";

import { redirect } from "next/navigation";

import { api, data } from "@/lib/api";

export interface FormState {
  error?: string;
}

export async function createOrganization(_prev: FormState, formData: FormData): Promise<FormState> {
  const name = String(formData.get("name") ?? "").trim();
  const brandName = String(formData.get("brand_name") ?? "").trim();
  if (!name || !brandName) return { error: "Both names are required." };
  const client = await api("/o");
  const result = await client.POST("/api/v1/orgs", {
    body: { name, brand_name: brandName, default_currency: "INR", country: "IN", timezone: "Asia/Kolkata" },
  });
  if (!result.data) {
    return { error: "The organization could not be created. Check the names and try again." };
  }
  const org = result.data;
  const brands = data(
    await client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org.id } } }),
  );
  // A new business goes through the guided setup first (backlog 1.4.6).
  redirect(`/o/${org.id}/b/${brands[0]?.id ?? ""}/setup`);
}
