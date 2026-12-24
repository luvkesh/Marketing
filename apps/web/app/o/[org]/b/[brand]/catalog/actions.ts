"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { readCsvFile } from "@/lib/csv-file";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { productProblem, productReason, readAmount } from "@/lib/products";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/catalog`;
const AVAILABILITY = ["in_stock", "limited", "out_of_stock", "preorder", "discontinued", "not_applicable"] as const;
type Availability = (typeof AVAILABILITY)[number];

const availabilityOf = (form: FormData): Availability => {
  const value = text(form, "availability");
  return (AVAILABILITY as readonly string[]).includes(value) ? (value as Availability) : "not_applicable";
};

/** The API's reasons in the form's words ("Sku", "ISO 4217" are not words people use). */
function productState(state: FormState): FormState {
  return { ...state, details: state.details?.map(productReason) };
}

export async function createProduct(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const currency = text(form, "currency").toUpperCase() || "INR";
  const wrong = productProblem({ sku: text(form, "sku"), name: text(form, "name"), currency });
  if (wrong) return { error: wrong };
  const priceRead = readAmount(text(form, "price"), currency, "The price");
  if ("error" in priceRead) return { error: priceRead.error };
  const costRead = readAmount(text(form, "unit_cost"), currency, "Your cost");
  if ("error" in costRead) return { error: costRead.error };
  const price = priceRead.minor;
  const cost = costRead.minor;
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
      availability: availabilityOf(form),
      inventory_source: null,
    },
  });
  if (result.error) return productState(problemState(result.error));
  revalidatePath(base(org, brand));
  return { ok: `${result.data.name} added.` };
}

export async function importProducts(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const file = form.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "Choose a CSV file." };
  const read = await readCsvFile(file);
  if ("error" in read) return { error: read.error };
  const csvText = read.text;
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/products/import", {
    params: { path: { org_id: org, brand_id: brand } },
    body: csvText,
    bodySerializer: (body: string) => body,
    headers: { "Content-Type": "text/csv" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  // `archived_updated` is new in the API; read it loosely until the client is regenerated.
  const archived = Number((result.data as { archived_updated?: number }).archived_updated ?? 0);
  const note = archived
    ? ` ${archived} of the updated ${archived === 1 ? "product is" : "products are"} archived and stay${archived === 1 ? "s" : ""} under Archived until restored.`
    : "";
  return {
    ok: `Imported: ${result.data.created} new, ${result.data.updated} updated.${note}`,
    ...(read.note ? { details: [read.note] } : {}),
  };
}

/** A product's own details changed; its code (SKU) and currency stay as first saved. */
export async function updateProduct(
  org: string,
  brand: string,
  product: string,
  currency: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const name = text(form, "name");
  if (!name) return { error: "Give the product a name." };
  const priceRead = readAmount(text(form, "price"), currency, "The price");
  if ("error" in priceRead) return { error: priceRead.error };
  const costRead = readAmount(text(form, "unit_cost"), currency, "Your cost");
  if ("error" in costRead) return { error: costRead.error };
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/products/{product_id}", {
    params: { path: { org_id: org, brand_id: brand, product_id: product } },
    body: {
      name,
      category: optional(form, "category"),
      price_minor: priceRead.minor,
      unit_cost_minor: costRead.minor,
      availability: availabilityOf(form),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `${result.data.name} saved.` };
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
  // The product moves to the other list and its button with it: the page says so instead.
  redirect(`${base(org, brand)}?done=${status === "archived" ? "archived" : "restored"}`);
}
