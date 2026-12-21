/**
 * The country a business works from (organization.country, ISO 3166-1 alpha-2). It decides
 * how plain numbers are grouped and which calling code a phone number written without one
 * is given. Calling codes are the ITU's E.164 country codes.
 */
import type { Locale } from "@/lib/i18n";

const CALLING_CODES: Record<string, string> = {
  AE: "971", AR: "54", AT: "43", AU: "61", BD: "880", BE: "32", BH: "973", BR: "55", BT: "975", CA: "1",
  CH: "41", CL: "56", CN: "86", CO: "57", CZ: "420", DE: "49", DK: "45", EG: "20", ES: "34", FI: "358",
  FR: "33", GB: "44", GR: "30", HK: "852", ID: "62", IE: "353", IL: "972", IN: "91", IT: "39", JP: "81",
  KE: "254", KR: "82", KW: "965", LK: "94", MV: "960", MX: "52", MY: "60", NG: "234", NL: "31", NO: "47",
  NP: "977", NZ: "64", OM: "968", PH: "63", PK: "92", PL: "48", PT: "351", QA: "974", SA: "966", SE: "46",
  SG: "65", TH: "66", TR: "90", US: "1", VN: "84", ZA: "27",
};

export const DEFAULT_COUNTRY = "IN";

/** Each listed country's own currency (ISO 4217), for a market whose currency is left empty. */
const CURRENCIES: Record<string, string> = {
  AE: "AED", AR: "ARS", AT: "EUR", AU: "AUD", BD: "BDT", BE: "EUR", BH: "BHD", BR: "BRL", BT: "BTN", CA: "CAD",
  CH: "CHF", CL: "CLP", CN: "CNY", CO: "COP", CZ: "CZK", DE: "EUR", DK: "DKK", EG: "EGP", ES: "EUR", FI: "EUR",
  FR: "EUR", GB: "GBP", GR: "EUR", HK: "HKD", ID: "IDR", IE: "EUR", IL: "ILS", IN: "INR", IT: "EUR", JP: "JPY",
  KE: "KES", KR: "KRW", KW: "KWD", LK: "LKR", MV: "MVR", MX: "MXN", MY: "MYR", NG: "NGN", NL: "EUR", NO: "NOK",
  NP: "NPR", NZ: "NZD", OM: "OMR", PH: "PHP", PK: "PKR", PL: "PLN", PT: "EUR", QA: "QAR", SA: "SAR", SE: "SEK",
  SG: "SGD", TH: "THB", TR: "TRY", US: "USD", VN: "VND", ZA: "ZAR",
};

/** "AED" for AE; null for a country outside the list. */
export const currencyOf = (country: string): string | null => CURRENCIES[country.toUpperCase()] ?? null;

/** The countries offered, with the current one kept even if it is not in the list. */
export function countryChoices(current: string): string[] {
  const all = Object.keys(CALLING_CODES);
  return all.includes(current) ? all : [current, ...all];
}

/** "India" in the person's language; the code itself when the name is not known. */
export function countryName(code: string, locale: Locale): string {
  try {
    return new Intl.DisplayNames([locale], { type: "region" }).of(code) ?? code;
  } catch {
    return code;
  }
}

/** "91" for IN. A country outside the list has no known code: its numbers need one written. */
export const callingCode = (country: string): string | null => CALLING_CODES[country.toUpperCase()] ?? null;

/** The locale plain numbers are grouped in: 1,00,000 in India, 100,000 elsewhere. */
export const numberLocale = (country: string): string => `en-${/^[A-Za-z]{2}$/.test(country) ? country.toUpperCase() : DEFAULT_COUNTRY}`;
