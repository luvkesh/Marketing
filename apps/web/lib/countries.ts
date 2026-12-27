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

/**
 * The offered countries' English names, fixed here rather than taken from the runtime: Node's
 * and a browser's ICU name some differently ("Hong Kong SAR China" against "Hong Kong"), and a
 * name drawn during render must be the same on the server and in the browser (hydration).
 */
const ENGLISH_NAMES: Record<string, string> = {
  AE: "United Arab Emirates", AR: "Argentina", AT: "Austria", AU: "Australia", BD: "Bangladesh", BE: "Belgium",
  BH: "Bahrain", BR: "Brazil", BT: "Bhutan", CA: "Canada", CH: "Switzerland", CL: "Chile", CN: "China",
  CO: "Colombia", CZ: "Czechia", DE: "Germany", DK: "Denmark", EG: "Egypt", ES: "Spain", FI: "Finland",
  FR: "France", GB: "United Kingdom", GR: "Greece", HK: "Hong Kong", ID: "Indonesia", IE: "Ireland",
  IL: "Israel", IN: "India", IT: "Italy", JP: "Japan", KE: "Kenya", KR: "South Korea", KW: "Kuwait",
  LK: "Sri Lanka", MV: "Maldives", MX: "Mexico", MY: "Malaysia", NG: "Nigeria", NL: "Netherlands", NO: "Norway",
  NP: "Nepal", NZ: "New Zealand", OM: "Oman", PH: "Philippines", PK: "Pakistan", PL: "Poland", PT: "Portugal",
  QA: "Qatar", SA: "Saudi Arabia", SE: "Sweden", SG: "Singapore", TH: "Thailand", TR: "Türkiye",
  US: "United States", VN: "Vietnam", ZA: "South Africa",
};

/** "India" in the person's language; the code itself when the name is not known. */
export function countryName(code: string, locale: Locale): string {
  const fixed = locale.startsWith("en") ? ENGLISH_NAMES[code.toUpperCase()] : undefined;
  if (fixed) return fixed;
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

/**
 * Each listed country's time zones (IANA), its main one first: the zone a new business
 * starts in when the browser's own zone is not one of the country's.
 */
const TIME_ZONES: Record<string, readonly string[]> = {
  AE: ["Asia/Dubai"], AR: ["America/Argentina/Buenos_Aires", "America/Argentina/Cordoba", "America/Argentina/Mendoza"],
  AT: ["Europe/Vienna"], AU: ["Australia/Sydney", "Australia/Melbourne", "Australia/Brisbane", "Australia/Adelaide", "Australia/Perth", "Australia/Hobart", "Australia/Darwin"],
  BD: ["Asia/Dhaka"], BE: ["Europe/Brussels"], BH: ["Asia/Bahrain"], BR: ["America/Sao_Paulo", "America/Manaus", "America/Fortaleza", "America/Recife", "America/Belem", "America/Bahia"],
  BT: ["Asia/Thimphu"], CA: ["America/Toronto", "America/Vancouver", "America/Edmonton", "America/Winnipeg", "America/Halifax", "America/St_Johns", "America/Regina"],
  CH: ["Europe/Zurich"], CL: ["America/Santiago"], CN: ["Asia/Shanghai", "Asia/Urumqi"], CO: ["America/Bogota"], CZ: ["Europe/Prague"],
  DE: ["Europe/Berlin"], DK: ["Europe/Copenhagen"], EG: ["Africa/Cairo"], ES: ["Europe/Madrid", "Atlantic/Canary"], FI: ["Europe/Helsinki"],
  FR: ["Europe/Paris"], GB: ["Europe/London"], GR: ["Europe/Athens"], HK: ["Asia/Hong_Kong"], ID: ["Asia/Jakarta", "Asia/Makassar", "Asia/Jayapura", "Asia/Pontianak"],
  IE: ["Europe/Dublin"], IL: ["Asia/Jerusalem"], IN: ["Asia/Kolkata"], IT: ["Europe/Rome"], JP: ["Asia/Tokyo"],
  KE: ["Africa/Nairobi"], KR: ["Asia/Seoul"], KW: ["Asia/Kuwait"], LK: ["Asia/Colombo"], MV: ["Indian/Maldives"],
  MX: ["America/Mexico_City", "America/Cancun", "America/Monterrey", "America/Tijuana", "America/Hermosillo", "America/Chihuahua"],
  MY: ["Asia/Kuala_Lumpur", "Asia/Kuching"], NG: ["Africa/Lagos"], NL: ["Europe/Amsterdam"], NO: ["Europe/Oslo"],
  NP: ["Asia/Kathmandu"], NZ: ["Pacific/Auckland"], OM: ["Asia/Muscat"], PH: ["Asia/Manila"], PK: ["Asia/Karachi"],
  PL: ["Europe/Warsaw"], PT: ["Europe/Lisbon", "Atlantic/Azores", "Atlantic/Madeira"], QA: ["Asia/Qatar"], SA: ["Asia/Riyadh"], SE: ["Europe/Stockholm"],
  SG: ["Asia/Singapore"], TH: ["Asia/Bangkok"], TR: ["Europe/Istanbul"],
  US: ["America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "America/Phoenix", "America/Anchorage", "Pacific/Honolulu", "America/Detroit", "America/Boise", "America/Indiana/Indianapolis"],
  VN: ["Asia/Ho_Chi_Minh"], ZA: ["Africa/Johannesburg"],
};

// Old names some browsers still report, by today's names.
const RENAMED_ZONES: Record<string, string> = {
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Europe/Kiev": "Europe/Kyiv",
};

/**
 * The time zone a business in `country` starts in: the browser's own zone when it is one
 * of the country's, else the country's main zone ("UTC" for a country outside the list).
 */
export function zoneFor(country: string, browserZone?: string | null): string {
  const zones = TIME_ZONES[country.toUpperCase()] ?? [];
  const own = browserZone ? (RENAMED_ZONES[browserZone] ?? browserZone) : null;
  if (own && zones.includes(own)) return own;
  return zones[0] ?? "UTC";
}

/**
 * A first guess at where a business is, from the browser: the country whose time zone it
 * is in, else the region of its language ("en-GB"), else India. Only a guess: the person
 * picks the country.
 */
export function guessCountry(browserZone?: string | null, languages: readonly string[] = []): string {
  const own = browserZone ? (RENAMED_ZONES[browserZone] ?? browserZone) : null;
  if (own) {
    const found = Object.entries(TIME_ZONES).find(([, zones]) => zones.includes(own));
    if (found) return found[0];
  }
  for (const tag of languages) {
    const region = /^[A-Za-z]{2,3}[-_](?:[A-Za-z]{4}[-_])?([A-Za-z]{2})\b/.exec(tag)?.[1]?.toUpperCase();
    if (region && CALLING_CODES[region]) return region;
  }
  return DEFAULT_COUNTRY;
}

/**
 * A made-up mobile number written the way people in `country` write one, for examples in
 * hints ("+91 98765 43210" for India, "+971 50 123 4567" for the UAE). Numbers from the
 * ranges set aside for examples where a country has them (UK, US, Australia). Null for a
 * country with no example here.
 */
const PHONE_EXAMPLES: Record<string, string> = {
  IN: "+91 98765 43210",
  AE: "+971 50 123 4567",
  AU: "+61 491 570 006",
  CA: "+1 416 555 0123",
  GB: "+44 7700 900123",
  SG: "+65 8123 4567",
  US: "+1 202 555 0123",
};

export const phoneExample = (country: string | null | undefined): string | null =>
  PHONE_EXAMPLES[(country ?? "").toUpperCase()] ?? null;

/**
 * "With the country code, such as +971 50 123 4567." for a field's hint, from the business's
 * country. A country with no example gets its calling code ("+49 for Germany"); with no
 * country known, the hint names none.
 */
export function phoneHint(country: string | null | undefined): string {
  const example = phoneExample(country);
  if (example) return `With the country code, such as ${example}.`;
  const code = country ? callingCode(country) : null;
  if (code && country) return `With the country code, such as +${code} for ${countryName(country, "en-IN")}.`;
  return "With the country code, starting with +.";
}
