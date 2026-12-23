/**
 * Places an ad reaches (mos.core.places): a country ("IN"), a state ("IN-MH", ISO 3166-2)
 * or a city in a state ("IN-MH/Pune"). The API checks the same rules again; this keeps the
 * picker and the plain-words lines honest before it answers.
 */
import { countryChoices } from "@/lib/countries";

/** ISO 3166-2:IN (2023-11-23 change): 28 states and 8 union territories, as mos.core.places. */
export const INDIA_REGIONS: Readonly<Record<string, string>> = {
  "IN-AN": "Andaman and Nicobar Islands",
  "IN-AP": "Andhra Pradesh",
  "IN-AR": "Arunachal Pradesh",
  "IN-AS": "Assam",
  "IN-BR": "Bihar",
  "IN-CH": "Chandigarh",
  "IN-CG": "Chhattisgarh",
  "IN-DH": "Dadra and Nagar Haveli and Daman and Diu",
  "IN-DL": "Delhi",
  "IN-GA": "Goa",
  "IN-GJ": "Gujarat",
  "IN-HR": "Haryana",
  "IN-HP": "Himachal Pradesh",
  "IN-JK": "Jammu and Kashmir",
  "IN-JH": "Jharkhand",
  "IN-KA": "Karnataka",
  "IN-KL": "Kerala",
  "IN-LA": "Ladakh",
  "IN-LD": "Lakshadweep",
  "IN-MP": "Madhya Pradesh",
  "IN-MH": "Maharashtra",
  "IN-MN": "Manipur",
  "IN-ML": "Meghalaya",
  "IN-MZ": "Mizoram",
  "IN-NL": "Nagaland",
  "IN-OD": "Odisha",
  "IN-PY": "Puducherry",
  "IN-PB": "Punjab",
  "IN-RJ": "Rajasthan",
  "IN-SK": "Sikkim",
  "IN-TN": "Tamil Nadu",
  "IN-TS": "Telangana",
  "IN-TR": "Tripura",
  "IN-UP": "Uttar Pradesh",
  "IN-UK": "Uttarakhand",
  "IN-WB": "West Bengal",
};

/** The Indian states and union territories, by name. */
export const indiaRegions = (): [string, string][] =>
  Object.entries(INDIA_REGIONS).sort((a, b) => a[1].localeCompare(b[1]));

export type PlaceKind = "country" | "region" | "city";

export interface Place {
  code: string;
  kind: PlaceKind;
  country: string;
  region?: string;
  city?: string;
}

const COUNTRY = /^[A-Z]{2}$/;
const REGION = /^[A-Z]{2}-[A-Z0-9]{1,3}$/;
const CITY = /^\p{L}[\p{L}\p{M}\p{N} .'’-]*$/u;
export const MAX_CITY = 80;

/** A place from its code, or a plain-words reason it is not one. */
export function parsePlace(raw: string): Place | { error: string } {
  const text = raw.trim().replace(/\s+/g, " ");
  if (text.includes("/")) {
    const [r = "", ...rest] = text.split("/");
    const region = r.trim().toUpperCase();
    const city = rest.join("/").trim();
    if (!REGION.test(region)) return { error: `“${raw}”: a city needs its state, such as Pune in Maharashtra.` };
    if (region.startsWith("IN-") && !INDIA_REGIONS[region]) return { error: `“${region}” is not an Indian state or union territory.` };
    if (!city) return { error: "Write the city's name, such as Pune." };
    if (city.length > MAX_CITY) return { error: `A city's name is at most ${MAX_CITY} characters.` };
    if (!CITY.test(city)) return { error: `“${city}” is not a city name.` };
    return { code: `${region}/${city}`, kind: "city", country: region.slice(0, 2), region, city };
  }
  const code = text.toUpperCase();
  if (COUNTRY.test(code)) return { code, kind: "country", country: code };
  if (REGION.test(code)) {
    if (code.startsWith("IN-") && !INDIA_REGIONS[code]) return { error: `“${code}” is not an Indian state or union territory.` };
    return { code, kind: "region", country: code.slice(0, 2), region: code };
  }
  return { error: `“${raw}” is not a place. Pick a country, a state or a city.` };
}

/** Whether `inner` lies inside `outer` (and is not the same place). */
export function holds(outer: Place, inner: Place): boolean {
  if (outer.code === inner.code || outer.kind === "city") return false;
  if (outer.kind === "region") return inner.kind === "city" && inner.region === outer.region;
  return inner.country === outer.country && inner.kind !== "country";
}

/** What is wrong with a list of places, in plain words; null when the API will take them. */
export function placesProblem(codes: readonly string[], countryName: (code: string) => string): string | null {
  if (codes.length === 0) return "Pick at least one place, such as India.";
  const parsed: Place[] = [];
  for (const c of codes) {
    const p = parsePlace(c);
    if ("error" in p) return p.error;
    parsed.push(p);
  }
  for (const outer of parsed)
    for (const inner of parsed)
      if (holds(outer, inner))
        return `${placeLabel(inner.code, countryName)} is inside ${placeLabel(outer.code, countryName)}. Keep one of them.`;
  return null;
}

/** "Pune, Maharashtra", "Tamil Nadu", "India" (the country's name from `countryName`). */
export function placeLabel(code: string, countryName: (code: string) => string): string {
  const p = parsePlace(code);
  if ("error" in p) return code;
  const regionName = (r: string) => INDIA_REGIONS[r] ?? r;
  if (p.kind === "city") return `${p.city}, ${regionName(p.region ?? "")}`;
  if (p.kind === "region") return regionName(p.code);
  return countryName(p.code);
}

/** The countries offered in the picker (the same list as the business's country). */
export const placeCountries = (): string[] => countryChoices("IN");
