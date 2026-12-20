"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";

import { api } from "@/lib/api";
import { callingCode, countryName } from "@/lib/countries";
import { type FormState, problemState, text } from "@/lib/form";
import { asLocale, translator } from "@/lib/i18n";
import { LOCALE_COOKIE } from "@/lib/preferences";
import { preferences } from "@/lib/preferences-server";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/preferences`;

/** A year, as for the menu's and the theme's cookies. */
const MAX_AGE = 60 * 60 * 24 * 365;

/** The person's language: a preference cookie only, nothing about them is sent to the API. */
export async function setLanguage(_org: string, _brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const chosen = asLocale(text(form, "locale"));
  if (!chosen) return { error: translator((await preferences()).locale)("prefs.language.invalid") };
  (await cookies()).set(LOCALE_COOKIE, chosen, {
    path: "/",
    maxAge: MAX_AGE,
    sameSite: "lax",
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
  });
  // Every page renders its words again in the new language.
  revalidatePath("/", "layout");
  return { ok: translator(chosen)("prefs.language.saved") };
}

/**
 * The organization's default currency (PATCH /orgs/{id}; the API checks `org.update` and
 * records the change in the activity history). Saved amounts are never converted.
 */
export async function setCurrency(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const t = translator((await preferences()).locale);
  const currency = text(form, "currency").toUpperCase();
  if (!/^[A-Z]{3}$/.test(currency)) return { error: t("prefs.currency.invalid") };
  const client = await api(path(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}", {
    params: { path: { org_id: org } },
    body: { default_currency: currency },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}`, "layout");
  return { ok: t("prefs.currency.saved", { currency: result.data.default_currency }) };
}


/**
 * Moving to a new phone: removes the person's authenticator app at the sign-in service (the
 * API asks for a fresh sign-in with it first), so the next sign-in sets up the new one.
 */
export async function resetTwoStep(org: string, brand: string, _prev: FormState): Promise<FormState> {
  const t = translator((await preferences()).locale);
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/me/two-step/reset");
  if (!result.response.ok) return problemState(result.error as unknown);
  revalidatePath(path(org, brand));
  return { ok: t("prefs.two_step.reset_done") };
}

/**
 * The country the organization works from (PATCH /orgs/{id}, `org.update`, recorded in the
 * activity history). Only countries whose calling code we know are offered. Saved phone
 * numbers are not changed: the country applies to numbers written from now on.
 */
export async function setCountry(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const { locale } = await preferences();
  const t = translator(locale);
  const country = text(form, "country").toUpperCase();
  if (!callingCode(country)) return { error: t("prefs.country.invalid") };
  const client = await api(path(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}", {
    params: { path: { org_id: org } },
    body: { country },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}`, "layout");
  return { ok: t("prefs.country.saved", { country: countryName(result.data.country, locale) }) };
}
