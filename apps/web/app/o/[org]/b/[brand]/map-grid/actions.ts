"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, lines, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/map-grid`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

type Setup = {
  place_id: string | null;
  keywords: string[];
  size: number;
  spacing_m: number;
  region: string;
  language: string;
};

function body(s: Setup) {
  return {
    place_id: s.place_id,
    keywords: s.keywords,
    size: s.size as 3 | 5 | 7 | 9,
    spacing_m: s.spacing_m,
    region: s.region,
    language: s.language,
  };
}

async function current(org: string, brand: string) {
  const client = await api(root(org, brand));
  const got = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/map-grid/setup", {
    params: { path: path(org, brand) },
  });
  return { client, got };
}

/** Keeps the place a person picked from Google's matches (only its ID is stored). */
export async function pickPlace(
  org: string,
  brand: string,
  placeId: string | null,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const { client, got } = await current(org, brand);
  if (got.error) return problemState(got.error);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/map-grid/setup", {
    params: { path: path(org, brand) },
    body: body({ ...got.data, place_id: placeId }),
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: placeId ? "That's your business. Now add the words customers search." : "Cleared." };
}

/** Saves the search words and the grid's shape. */
export async function saveSetup(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const { client, got } = await current(org, brand);
  if (got.error) return problemState(got.error);
  const keywords = lines(form, "keywords").flatMap((l) => l.split(",")).map((k) => k.trim()).filter(Boolean);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/map-grid/setup", {
    params: { path: path(org, brand) },
    body: body({
      ...got.data,
      keywords,
      size: Number(text(form, "size") || got.data.size),
      spacing_m: Number(text(form, "spacing_m") || got.data.spacing_m),
    }),
  });
  if (result.error) return problemState(result.error, undefined, { keywords: "Search words", spacing_m: "Distance between points" });
  revalidatePath(root(org, brand));
  return { ok: "Saved. The next check uses it." };
}

/** Checks one search word over the whole grid: with Google, or with test data. */
export async function startCheck(
  org: string,
  brand: string,
  keyword: string,
  realm: "live" | "demo",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/map-grid-checks", {
    params: { path: path(org, brand) },
    body: { keyword, realm },
  });
  if (result.error) {
    const code = (result.error as { code?: string }).code;
    if (code === "no_places_key") return { error: "Google Maps is not set up for AutoGrow X yet. Try it with test data meanwhile." };
    if (code === "no_place") return { error: "Pick your business on Google first." };
    if (code === "checked_today") return { error: "This word was checked today. You can check it again tomorrow." };
    return problemState(result.error);
  }
  revalidatePath(root(org, brand));
  return {
    ok: result.data.status === "running" ? "Checking every point with Google. It takes a minute or two." : "Done. The grid is below.",
  };
}
