"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { toMinor } from "@/lib/money";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/catalog`;
const AVAILABILITY = ["in_stock", "limited", "out_of_stock", "preorder", "discontinued", "not_applicable"] as const;
type Availability = (typeof AVAILABILITY)[number];

function amount(form: FormData, key: string, currency: string): number | null | "invalid" {
  const raw = text(form, key);
  if (!raw) return null;
  const minor = toMinor(raw, currency);
  return minor === null || minor < 0 ? "invalid" : minor;
}

export async function createProduct(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const currency = text(form, "currency").toUpperCase() || "INR";
  const price = amount(form, "price", currency);
  const cost = amount(form, "unit_cost", currency);
  if (price === "invalid" || cost === "invalid") {
    return { error: `Prices are amounts like 1299.50, with no more decimals than ${currency} allows.` };
  }
  const availability = text(form, "availability");
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/products", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      sku: text(form, "sku"),
      name: text(form, "name"),
      currency,
      category: optional(form, "category"),
      description: optional(form, "description"),
      price_minor: price,
      unit_cost_minor: cost,
      availability: (AVAILABILITY as readonly string[]).includes(availability)
        ? (availability as Availability)
        : "not_applicable",
      inventory_source: null,
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `${result.data.name} added.` };
}

export async function importProducts(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const file = form.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "Choose a CSV file." };
  if (file.size > 2 * 1024 * 1024) return { error: "CSV files are limited to 2 MB." };
  const csvText = await file.text();
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/products/import", {
    params: { path: { org_id: org, brand_id: brand } },
    body: csvText,
    bodySerializer: (body: string) => body,
    headers: { "Content-Type": "text/csv" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Imported: ${result.data.created} new, ${result.data.updated} updated.` };
}

export async function setProductStatus(
  org: string,
  brand: string,
  product: string,
  status: "active" | "archived",
  _prev: FormState,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/products/{product_id}", {
    params: { path: { org_id: org, brand_id: brand, product_id: product } },
    body: { status },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: status === "archived" ? "Archived." : "Restored." };
}
