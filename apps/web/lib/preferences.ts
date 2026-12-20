/**
 * The person's display choices: light, dark or auto (follow the device) theme, and the
 * language of the app's own words. Both are kept in this browser as preference cookies
 * (never localStorage: tools/semgrep/mos.yaml mos-web-no-browser-storage), so the server
 * renders the right theme and language on the first paint, without a flash.
 *
 * The theme is written here in the browser and applied at once; the language is set by a
 * server action (it changes the words the server renders). The currency is not a personal
 * choice: it is the organization's default currency, stored by the API.
 */
import { asLocale, DEFAULT_LOCALE, type Locale } from "@/lib/i18n";

import { cookieValue, writeCookie } from "./nav-state";

export const THEME_COOKIE = "mos.theme";
export const LOCALE_COOKIE = "mos.locale";

/** A code just sent to a new number for sign-in codes, waiting to be typed back in
 * Preferences: `channel:challenge id:masked number`, for the code's ten minutes. */
export const PENDING_CODE_COOKIE = "mos.second_step.pending";

export const THEMES = ["auto", "light", "dark"] as const;
export type Theme = (typeof THEMES)[number];

/** A stored theme; anything unknown or missing means auto. */
export function asTheme(value: string | null | undefined): Theme {
  return THEMES.find((t) => t === value) ?? "auto";
}

/** The `data-theme` attribute for <html>: none for auto, so the device's setting applies. */
export function themeAttribute(theme: Theme): "light" | "dark" | undefined {
  return theme === "auto" ? undefined : theme;
}

/**
 * The language of the signed-in app: the person's choice, else English (India). The
 * browser's languages are not used here (unlike public pages): Hindi is offered as a
 * preview the person turns on.
 */
export function chosenLocale(value: string | null | undefined): Locale {
  return asLocale(value) ?? DEFAULT_LOCALE;
}

export const themeSnapshot = (): string => cookieValue(document.cookie, THEME_COOKIE);

/** The browser bar colour for light and dark pages (the landing page's own backgrounds). */
export const THEME_COLOR = { light: "#ffffff", dark: "#0d0e12" } as const;

/**
 * The `theme-color` entries: one per device setting, both following the person's choice when
 * they picked light or dark, so the browser bar matches the page and not only the device.
 */
export function themeColors(theme: Theme): { media: string; color: string }[] {
  const pick = (device: "light" | "dark") => THEME_COLOR[theme === "auto" ? device : theme];
  return [
    { media: "(prefers-color-scheme: light)", color: pick("light") },
    { media: "(prefers-color-scheme: dark)", color: pick("dark") },
  ];
}

/** Remember the theme for a year and apply it to the page now. */
export function setTheme(theme: Theme): void {
  const attribute = themeAttribute(theme);
  if (attribute) document.documentElement.dataset.theme = attribute;
  else delete document.documentElement.dataset.theme;
  for (const { media, color } of themeColors(theme)) {
    document.querySelector(`meta[name="theme-color"][media="${media}"]`)?.setAttribute("content", color);
  }
  writeCookie(THEME_COOKIE, theme === "auto" ? null : theme);
}

/** Currencies offered as the organization's default; any ISO 4217 code saved earlier stays shown. */
export const CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "SAR", "SGD", "AUD", "CAD", "JPY"] as const;

export function currencyChoices(current: string): string[] {
  const all: string[] = [...CURRENCIES];
  return all.includes(current) ? all : [current, ...all];
}

/** "US Dollar (USD)" in the person's language. */
export function currencyName(code: string, locale: Locale): string {
  try {
    const name = new Intl.DisplayNames([locale], { type: "currency" }).of(code);
    return name && name !== code ? `${name} (${code})` : code;
  } catch {
    return code;
  }
}

/** Roles that may change the organization's default currency (the API's `org.update`). */
export const CURRENCY_ROLES: readonly string[] = ["owner", "admin"];
