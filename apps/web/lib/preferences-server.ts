import "server-only";

import type { ApiClient } from "@mos/api-client";
import { cookies } from "next/headers";

import type { Locale } from "@/lib/i18n";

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
