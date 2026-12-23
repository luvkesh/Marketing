"use server";

import type { Schemas } from "@mos/api-client";
import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { currencyOf } from "@/lib/countries";
import { type FormState, problemState, text } from "@/lib/form";
import { glossaryOf } from "@/lib/languages";
import { refsOf } from "@/lib/ads";

type Language = Schemas["LanguagesIn"]["main_language"];
const base = (org: string, brand: string) => `/o/${org}/b/${brand}/languages`;
const STATUSES = ["active", "planned", "paused", "exited"] as const;
type Status = (typeof STATUSES)[number];

/** The languages the business writes in, its main one and the words never translated. */
export async function saveLanguages(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const languages = [...new Set(form.getAll("languages").map(String))];
  const main = text(form, "main_language");
  if (!languages.length) return { error: "Tick at least one language." };
  if (!languages.includes(main)) return { error: "Your main language must be one of the ticked ones." };
  const client = await api(base(org, brand));
  const saved = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/languages", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      languages: languages as Language[],
      main_language: main as Language,
      glossary: glossaryOf(String(form.get("glossary") ?? "")),
    },
  });
  if (saved.error) return problemState(saved.error);
  revalidatePath(base(org, brand));
  return { ok: "Languages saved." };
}

function marketBody(form: FormData) {
  const status = text(form, "status");
  return {
    country: text(form, "country").toUpperCase(),
    region: text(form, "region"),
    places: refsOf(text(form, "places")),
    languages: [...new Set(form.getAll("languages").map(String))],
    currency: text(form, "currency").toUpperCase(),
    status: (STATUSES as readonly string[]).includes(status) ? (status as Status) : "active",
  };
}

/** A new market: a country (and a region's name), its states or cities, languages and currency. */
export async function addMarket(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const body = marketBody(form);
  // Left empty, a new market is priced in its country's own currency (AED for Dubai).
  if (!body.currency) body.currency = currencyOf(body.country) ?? "";
  // The state and city picker lists places in India only.
  if (body.country !== "IN" && body.places.length) {
    return { error: "States and cities can be picked for India only. Leave them out, or choose India." };
  }
  if (!/^[A-Z]{3}$/.test(body.currency)) return { error: "Write the currency as its three-letter code, such as INR or AED." };
  // A market with no language gets no posts written for it.
  if (!body.languages.length) return { error: "Tick at least one language for this market." };
  const client = await api(base(org, brand));
  const made = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/markets", {
    params: { path: { org_id: org, brand_id: brand } },
    body,
  });
  if (made.error) return problemState(made.error);
  revalidatePath(base(org, brand));
  return { ok: "Market added." };
}

/** A market changed; its currency stays while versions are written for it (the API says so). */
export async function saveMarket(org: string, brand: string, market: string, _prev: FormState, form: FormData): Promise<FormState> {
  const body = marketBody(form);
  if (!/^[A-Z]{3}$/.test(body.currency)) return { error: "Write the currency as its three-letter code, such as INR or AED." };
  const client = await api(base(org, brand));
  const saved = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/markets/{market_id}", {
    params: { path: { org_id: org, brand_id: brand, market_id: market } },
    body,
  });
  if (saved.error)
    return problemState(
      saved.error,
      "That did not save. A market keeps its currency and languages once posts are written for it: add a new market instead.",
    );
  revalidatePath(base(org, brand));
  return { ok: "Market saved." };
}
