import "server-only";

import type { ApiClient } from "@mos/api-client";
import { cookies } from "next/headers";

import { callingCode, DEFAULT_COUNTRY } from "@/lib/countries";
import type { Locale } from "@/lib/i18n";

import { COMPACT_KEY, GROUPS_KEY, type SavedNav } from "./nav-state";
import { asTheme, chosenLocale, LOCALE_COOKIE, THEME_COOKIE, type Theme } from "./preferences";

/** The person's theme and language from their preference cookies (lib/preferences.ts). */
export async function preferences(): Promise<{ theme: Theme; locale: Locale }> {
  const jar = await cookies();
  return {
    theme: asTheme(jar.get(THEME_COOKIE)?.value),
    locale: chosenLocale(jar.get(LOCALE_COOKIE)?.value),
  };
}

/**
 * The menu as the person left it (lib/nav-state.ts), so the server draws it that way. A menu
 * drawn with defaults and changed after hydration moved a group under a click: the click
 * then closed the group it meant to open.
 */
export async function navCookies(): Promise<SavedNav> {
  const jar = await cookies();
  return { groups: jar.get(GROUPS_KEY)?.value ?? "", compact: jar.get(COMPACT_KEY)?.value ?? "" };
}

/**
 * The organization's default currency, for the starting value of currency fields. A
 * failed read falls back to INR: it only pre-fills a field the person can change.
 */
export async function defaultCurrency(client: ApiClient, org: string): Promise<string> {
  try {
    const result = await client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } });
    return result.data?.default_currency ?? "INR";
  } catch {
    return "INR";
  }
}

/**
 * The country the organization works from (lib/countries.ts). A failed read falls back to
 * India, which is what every organization had before the country was kept.
 */
export async function orgCountry(client: ApiClient, org: string): Promise<string> {
  try {
    const result = await client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } });
    return result.data?.country ?? DEFAULT_COUNTRY;
  } catch {
    return DEFAULT_COUNTRY;
  }
}

/**
 * The calling code given to a phone number written without one: the organization's
 * country's. The API needs one, so a country whose code we do not know keeps India's.
 */
export async function defaultCallingCode(client: ApiClient, org: string): Promise<string> {
  return callingCode(await orgCountry(client, org)) ?? callingCode(DEFAULT_COUNTRY)!;
}
