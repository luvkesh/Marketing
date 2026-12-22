"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/page-tests`;

/** What the form calls the API's fields, for its error messages. */
const LABELS = {
  baseline: "Enquiries per 100 visits now",
  minimum_detectable_effect: "Smallest change worth finding",
  max_days: "Longest run",
  alpha: "Chance of a false winner",
  power: "Chance to find a real change",
  page_ref: "Page",
  slug: "Address of the new page",
};

/** A test of one live page of the site; its variants are added next. */
export async function createPageTest(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const [site, pageRef] = text(form, "page").split("|", 2);
  if (!site || !pageRef) return { error: "Choose the page to test." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/page-tests", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      name: text(form, "name"),
      hypothesis: text(form, "hypothesis"),
      site_id: site,
      page_ref: pageRef,
      kpi_key: "landing_key_event_rate",
      baseline: text(form, "baseline"),
      minimum_detectable_effect: text(form, "effect"),
      alpha: text(form, "alpha") || "0.05",
      power: text(form, "power") || "0.8",
      max_days: Number(text(form, "max_days") || "28"),
    },
  });
  if (result.error) return problemState(result.error, undefined, LABELS);
  revalidatePath(root(org, brand));
  return { ok: "Test made. Now add the new version of the page." };
}

/** A variant: a new page drafted from the original's text with the changes given. */
export async function addVariant(
  org: string,
  brand: string,
  test: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const fields: Record<string, string> = {};
  for (const key of ["title", "body"]) {
    const value = text(form, key);
    if (value) fields[key] = value;
  }
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/page-tests/{test_id}/variants", {
    params: { path: { org_id: org, brand_id: brand, test_id: test } },
    body: { name: text(form, "name"), slug: text(form, "slug"), fields },
  });
  if (result.error) return problemState(result.error, undefined, LABELS);
  revalidatePath(root(org, brand));
  return { ok: "Drafted. Check, approve and publish it on the Website page, then set its canonical address." };
}

export async function startPageTest(org: string, brand: string, test: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/page-tests/{test_id}/start", {
    params: { path: { org_id: org, brand_id: brand, test_id: test } },
  });
  if (result.error) return problemState(result.error, undefined, LABELS);
  revalidatePath(root(org, brand));
  return { ok: "Started." };
}

/** Ends the test; with a winner, its text is drafted onto the original page for review. */
export async function endPageTest(
  org: string,
  brand: string,
  test: string,
  winner: string | null,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/page-tests/{test_id}/end", {
    params: { path: { org_id: org, brand_id: brand, test_id: test } },
    body: { accept_variant_id: winner },
  });
  if (result.error) return problemState(result.error, undefined, LABELS);
  revalidatePath(root(org, brand));
  return {
    ok: winner
      ? "Ended. The winning text is drafted on the original page for review, and the test pages are being taken down."
      : "Ended. The test pages are being taken down.",
  };
}
