/**
 * What the setup steps fill in for the person from their website scan (owner, 2026-12-20:
 * "the AI should scan all of this and bring back information ... pre-filled in these forms,
 * and then the user just has to edit"). Pure code over what the scan read: nothing here guesses
 * beyond what the pages say, and every filled-in answer is marked so the screen can show
 * "From your website". An answer the person already saved always wins over the scan.
 */
import type { Schemas } from "@mos/api-client";

import type { ArtName } from "./art";
import { BUSINESS_MODELS, COUNTRIES, QUICK_GOALS, instagramHandleOf } from "./onboarding";

type Found = Schemas["BrandScanFoundOut"];
type Profile = Schemas["CompanyProfileContent"];
type BusinessModel = (typeof BUSINESS_MODELS)[number];

export interface Filled<T> {
  value: T;
  /** True when the value came from the website scan rather than the person. */
  fromSite: boolean;
}

/** schema.org business types (https://schema.org/LocalBusiness and its subtypes) in plain words. */
const KINDS: Record<string, { kind: string; industry: string; models?: BusinessModel[] }> = {
  TravelAgency: { kind: "Travel agency", industry: "Travel", models: ["b2c"] },
  Hotel: { kind: "Hotel", industry: "Travel and hospitality", models: ["b2c"] },
  Resort: { kind: "Resort", industry: "Travel and hospitality", models: ["b2c"] },
  LodgingBusiness: { kind: "Hotel or stay", industry: "Travel and hospitality", models: ["b2c"] },
  Restaurant: { kind: "Restaurant", industry: "Food and drink", models: ["b2c"] },
  CafeOrCoffeeShop: { kind: "Café", industry: "Food and drink", models: ["b2c"] },
  Bakery: { kind: "Bakery", industry: "Food and drink", models: ["b2c"] },
  FoodEstablishment: { kind: "Food business", industry: "Food and drink", models: ["b2c"] },
  Store: { kind: "Shop", industry: "Retail", models: ["b2c"] },
  OnlineStore: { kind: "Online shop", industry: "Retail", models: ["d2c"] },
  ClothingStore: { kind: "Clothing shop", industry: "Fashion", models: ["b2c"] },
  JewelryStore: { kind: "Jewellery shop", industry: "Fashion", models: ["b2c"] },
  ElectronicsStore: { kind: "Electronics shop", industry: "Retail", models: ["b2c"] },
  BeautySalon: { kind: "Beauty salon", industry: "Beauty", models: ["services"] },
  HealthAndBeautyBusiness: { kind: "Health and beauty", industry: "Beauty", models: ["services"] },
  MedicalBusiness: { kind: "Clinic", industry: "Health", models: ["services"] },
  MedicalClinic: { kind: "Clinic", industry: "Health", models: ["services"] },
  Dentist: { kind: "Dental clinic", industry: "Health", models: ["services"] },
  EducationalOrganization: { kind: "Education", industry: "Education", models: ["services"] },
  School: { kind: "School", industry: "Education", models: ["services"] },
  ProfessionalService: { kind: "Professional services", industry: "Services", models: ["services"] },
  LegalService: { kind: "Law firm", industry: "Legal", models: ["services"] },
  AccountingService: { kind: "Accounting firm", industry: "Finance", models: ["services"] },
  FinancialService: { kind: "Financial services", industry: "Finance", models: ["services"] },
  RealEstateAgent: { kind: "Real estate agency", industry: "Real estate", models: ["services"] },
  AutoDealer: { kind: "Car dealer", industry: "Automotive", models: ["b2c"] },
  SportsActivityLocation: { kind: "Sports and fitness", industry: "Fitness", models: ["services"] },
  ExerciseGym: { kind: "Gym", industry: "Fitness", models: ["services"] },
  SoftwareApplication: { kind: "Software", industry: "Technology", models: ["saas"] },
  WebApplication: { kind: "Web app", industry: "Technology", models: ["saas"] },
  MobileApplication: { kind: "Mobile app", industry: "Technology", models: ["b2c"] },
};
/** Types that say only "a business", not what kind. */
const GENERIC_KINDS = new Set(["Organization", "Corporation", "LocalBusiness", "OnlineBusiness", "Brand"]);

/** "TravelAgency" → "Travel agency", for a type the table does not name. */
export function kindWords(type: string): string {
  const words = type.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function kindOf(found: Found | null): { kind: string; industry: string | null; models: BusinessModel[] } | null {
  for (const type of found?.kinds ?? []) {
    const known = KINDS[type];
    if (known) return { kind: known.kind, industry: known.industry, models: known.models ?? [] };
  }
  const other = (found?.kinds ?? []).find((t) => !GENERIC_KINDS.has(t));
  return other ? { kind: kindWords(other), industry: null, models: [] } : null;
}

/** ISO 639-1 codes the scan may find, in the words people use. */
export const LANGUAGE_NAMES: Record<string, string> = {
  en: "English",
  hi: "Hindi",
  ar: "Arabic",
  bn: "Bengali",
  gu: "Gujarati",
  kn: "Kannada",
  ml: "Malayalam",
  mr: "Marathi",
  pa: "Punjabi",
  ta: "Tamil",
  te: "Telugu",
  ur: "Urdu",
  fr: "French",
  de: "German",
  es: "Spanish",
  it: "Italian",
  pt: "Portuguese",
  ru: "Russian",
  zh: "Chinese",
  ja: "Japanese",
};

/** Quick picks for the language and sales channel chips. */
export const LANGUAGE_PICKS = ["English", "Hindi", "Arabic", "Tamil", "Marathi", "Bengali"] as const;
export const CHANNEL_PICKS = ["Website", "Mobile app", "WhatsApp", "Instagram", "Phone", "Shop or office", "Marketplaces"] as const;

const CHANNEL_OF_SOCIAL: Record<string, string> = {
  instagram: "Instagram",
  whatsapp: "WhatsApp",
  app_store: "Mobile app",
  google_play: "Mobile app",
  facebook: "Facebook",
  youtube: "YouTube",
};

/** The flag emoji of a two-letter country code ("IN" → 🇮🇳). */
export function flagOf(code: string): string {
  if (!/^[A-Z]{2}$/.test(code)) return "";
  return String.fromCodePoint(...[...code].map((c) => 0x1f1e6 + c.charCodeAt(0) - 65));
}

const uniq = <T>(list: readonly T[]): T[] => [...new Set(list)];

/** The short line about what they sell: the site's own description, else its products' names. */
function sellsOf(found: Found | null): string | null {
  if (!found) return null;
  if (found.description?.text) return found.description.text;
  const names = found.products.map((p) => p.name);
  if (names.length === 0) return found.tagline?.text ?? null;
  const shown = names.slice(0, 3).join(", ");
  return names.length > 3 ? `${shown} and ${names.length - 3} more` : shown;
}

export interface BusinessPrefill {
  business_category: Filled<string>;
  industry: Filled<string>;
  products_and_services_summary: Filled<string>;
  business_models: Filled<BusinessModel[]>;
  countries: Filled<string[]>;
  languages: Filled<string[]>;
  sales_channels: Filled<string[]>;
  unique_selling_propositions: Filled<string[]>;
}

function pick<T>(saved: T | null | undefined, fromScan: T | null | undefined, empty: T, isEmpty: (v: T) => boolean): Filled<T> {
  if (saved !== null && saved !== undefined && !isEmpty(saved)) return { value: saved, fromSite: false };
  if (fromScan !== null && fromScan !== undefined && !isEmpty(fromScan)) return { value: fromScan, fromSite: true };
  return { value: empty, fromSite: false };
}
const blank = (v: string) => !v.trim();
const none = (v: readonly unknown[]) => v.length === 0;

/**
 * The business step's answers: what the person saved, else what the scan read. `markets` are
 * the countries already added (they stay ticked).
 */
export function businessPrefill(
  profile: Partial<Profile> | null | undefined,
  found: Found | null,
  markets: readonly string[] = [],
): BusinessPrefill {
  const kind = kindOf(found);
  const currencies = new Set((found?.products ?? []).map((p) => p.currency).filter(Boolean));
  const scanCountries = uniq([
    ...(found?.countries ?? []),
    ...COUNTRIES.filter((c) => currencies.has(c.currency)).map((c) => c.code),
  ]).filter((code) => COUNTRIES.some((c) => c.code === code));
  const scanLanguages = uniq((found?.languages ?? []).map((l) => LANGUAGE_NAMES[l]).filter((l): l is string => Boolean(l)));
  const socials = found?.socials ?? [];
  const scanChannels = found
    ? uniq(["Website", ...socials.map((s) => CHANNEL_OF_SOCIAL[s.platform]).filter((c): c is string => Boolean(c))])
    : [];
  const priced = (found?.products ?? []).some((p) => p.price_minor !== null);
  const scanModels = uniq([...(kind?.models ?? []), ...(priced && !kind?.models?.length ? (["b2c"] as const) : [])]);
  const countries: Filled<string[]> = markets.length
    ? { value: [...markets], fromSite: false }
    : scanCountries.length
      ? { value: scanCountries, fromSite: true }
      : { value: ["IN"], fromSite: false };
  const languages = pick(profile?.languages, scanLanguages, ["English"], none);
  return {
    business_category: pick(profile?.business_category, kind?.kind, "", blank),
    industry: pick(profile?.industry, kind?.industry, "", blank),
    products_and_services_summary: pick(profile?.products_and_services_summary, sellsOf(found), "", blank),
    business_models: pick(profile?.business_models, scanModels, [], none),
    countries,
    languages,
    sales_channels: pick(profile?.sales_channels, scanChannels, [], none),
    unique_selling_propositions: pick(profile?.unique_selling_propositions, [], [], none),
  };
}

/** The Instagram username: the one given, else the one the site links to. */
export function instagramPrefill(profile: Partial<Profile> | null | undefined, found: Found | null): Filled<string> {
  if (profile?.instagram) return { value: profile.instagram, fromSite: false };
  const linked = found?.socials.find((s) => s.platform === "instagram")?.url;
  const handle = linked ? instagramHandleOf(linked) : null;
  return handle ? { value: handle, fromSite: true } : { value: "", fromSite: false };
}

/**
 * Goals worth suggesting from what the site shows: a site with products to buy → more sales;
 * a WhatsApp link or a business that sells to businesses → more enquiries; always "get better
 * known". The person picks; nothing is created until they save.
 */
export function suggestedGoals(found: Found | null, models: readonly string[]): string[] {
  const out: string[] = [];
  if (found?.products.length || models.some((m) => m === "b2c" || m === "d2c")) out.push("More sales");
  if (found?.socials.some((s) => s.platform === "whatsapp") || models.includes("b2b") || models.includes("services")) {
    out.push("More enquiries");
  }
  out.push("Get better known");
  return out.filter((g) => QUICK_GOALS.some((q) => q.name === g));
}

/** The 3D picture and glow of each way of selling, on the business step's tiles. */
export const MODEL_PICTURE: Record<BusinessModel, { art: ArtName; glow: "emerald" | "gold" | "blue" | "rose" | "violet"; label: string; hint: string }> = {
  b2c: { art: "users", glow: "emerald", label: "People", hint: "Consumers (B2C)" },
  b2b: { art: "building", glow: "blue", label: "Businesses", hint: "Other companies (B2B)" },
  d2c: { art: "shopping-bag", glow: "gold", label: "My own brand", hint: "Direct to buyers (D2C)" },
  saas: { art: "smartphone", glow: "violet", label: "Software", hint: "Subscriptions (SaaS)" },
  marketplace: { art: "package", glow: "gold", label: "Marketplace", hint: "Many sellers, one place" },
  services: { art: "handshake", glow: "rose", label: "Services", hint: "Time and expertise" },
  other: { art: "sparkles", glow: "emerald", label: "Something else", hint: "Tell us below" },
};

/** Monthly marketing spend stops for the slider, in the currency of the first market. */
export function spendStops(currency: string): { value: string; label: string }[] {
  const money = (n: number) =>
    new Intl.NumberFormat("en-IN", { style: "currency", currency, notation: "compact", maximumFractionDigits: 0 }).format(n);
  const steps = currency === "INR" ? [25_000, 100_000, 500_000, 2_000_000] : [500, 2_000, 10_000, 40_000];
  const [a, b, c, d] = steps as [number, number, number, number];
  return [
    { value: "", label: "Not sure yet" },
    { value: `Under ${money(a)} a month`, label: `Under ${money(a)}` },
    { value: `About ${money(a)} to ${money(b)} a month`, label: `${money(a)}–${money(b)}` },
    { value: `About ${money(b)} to ${money(c)} a month`, label: `${money(b)}–${money(c)}` },
    { value: `About ${money(c)} to ${money(d)} a month`, label: `${money(c)}–${money(d)}` },
    { value: `More than ${money(d)} a month`, label: `${money(d)}+` },
  ];
}
