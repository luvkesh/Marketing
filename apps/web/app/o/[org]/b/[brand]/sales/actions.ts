"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { readCsvFile } from "@/lib/csv-file";
import { type FormState, problemState, text } from "@/lib/form";
import { defaultCallingCode } from "@/lib/preferences-server";
import { importDetails } from "@/lib/sales";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/sales`;

/** Orders or leads from a CSV file; the same file twice adds nothing. */
export async function importSales(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const file = form.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "Choose a CSV file." };
  const read = await readCsvFile(file);
  if ("error" in read) return { error: read.error };
  const csv = read.text;
  const kind = text(form, "kind") === "conversions" ? "conversions" : "orders";
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/orders/import", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { kind, csv, default_calling_code: await defaultCallingCode(client, org) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  const r = result.data;
  return { ok: `Read ${r.rows} ${r.rows === 1 ? "row" : "rows"}.`, details: [...(read.note ? [read.note] : []), ...importDetails(r)] };
}

/** Sample orders and leads for the last 90 days, kept apart from real sales. */
export async function addSampleOrders(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/orders/demo", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { days: 90 },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  const r = result.data;
  return {
    ok: r.orders_created || r.conversions_created ? `Added ${r.orders_created} sample orders and ${r.conversions_created} sample leads.` : "The sample orders are already here.",
  };
}

/** A new key for the brand's systems; replaces the current one (accepted for one more day). */
export async function makeKey(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ingestion-keys", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  const r = result.data;
  return {
    ok: r.replaced ? "New key made. The old one is still accepted for 24 hours." : "Key made.",
    reveal: {
      label: `Secret for key ${r.key.id}`,
      value: r.secret,
      hint: "Copy it now: it is not shown again. Keep it in your systems' secret store.",
    },
  };
}

/** Stops a key at once. */
export async function stopKey(org: string, brand: string, key: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ingestion-keys/{key_id}/revoke", {
    params: { path: { org_id: org, brand_id: brand, key_id: key } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Stopped. Requests signed with it are refused from now on." };
}

/** The share of orders with a visit below which "shared equally" is not shown. */
export async function setLinearCoverage(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const raw = text(form, "linear_min_coverage_percent");
  const value = raw === "" ? Number.NaN : Number(raw);
  if (!Number.isInteger(value) || value < 0 || value > 100) return { error: "Give a whole number from 0 to 100." };
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/attribution-settings", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { linear_min_coverage_percent: value },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: `Saved: ${result.data.linear_min_coverage_percent}%.` };
}
