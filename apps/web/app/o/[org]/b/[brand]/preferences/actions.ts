"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";

import { api } from "@/lib/api";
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


/** What the person needs to add this app to their authenticator app. */
export type TwoStepSetup =
  | { ticket: string; secret: string; qr: string; expiresIn: number }
  | { error: string };

/** Step 1 of turning on two-step sign-in: a QR code and the secret, nothing saved yet. */
export async function startTwoStep(org: string, brand: string): Promise<TwoStepSetup> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/me/two-step/setup");
  if (!result.data) return { error: problemState(result.error as unknown).error ?? "That did not work. Try again." };
  return {
    ticket: result.data.ticket,
    secret: result.data.secret,
    qr: result.data.qr_svg_data_uri,
    expiresIn: result.data.expires_in_seconds,
  };
}

/** Step 2: the first code from the app turns it on (the API checks it, then the sign-in service). */
export async function confirmTwoStep(
  org: string,
  brand: string,
  ticket: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const t = translator((await preferences()).locale);
  const code = text(form, "code").replace(/\s+/g, "");
  if (!/^\d{6}$/.test(code)) return { error: t("prefs.two_step.code_invalid") };
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/me/two-step", { body: { ticket, code } });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  return { ok: t("prefs.two_step.turned_on") };
}

/** Turning it off needs a fresh sign-in with the code (the API asks for it). */
export async function turnOffTwoStep(org: string, brand: string, _prev: FormState): Promise<FormState> {
  const t = translator((await preferences()).locale);
  const client = await api(path(org, brand));
  const result = await client.DELETE("/api/v1/me/two-step");
  if (!result.response.ok) return problemState(result.error as unknown);
  revalidatePath(path(org, brand));
  return { ok: t("prefs.two_step.turned_off") };
}
