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
/** The AI team's setup answers (d2.business_profiler), when it wrote them. */
export type AiAnswers = Schemas["BusinessAnswersOut"];

export interface Filled<T> {
  value: T;
  /** True when the value was filled in for the person (by the AI team or the website scan). */
  fromSite: boolean;
  /** True when the AI team wrote it (else code read it from the site). */
  byAi?: boolean;
}

type AiDraft = Schemas["BusinessDraftOut"];
/** How long setup waits for the AI team's answers before it moves on with what code read. */
export const AI_WAIT_MS = 3 * 60_000;

/** Whether the AI team is still writing the answers from this read of the site. */
export function aiDrafting(draft: AiDraft | null, readId: string | null, now: Date): boolean {
  if (!draft || !readId || draft.site_read_id !== readId) return false;
  if (draft.status !== "requested" && draft.status !== "drafting") return false;
  return now.getTime() - new Date(draft.created_at).getTime() < AI_WAIT_MS;
}

/** Which badge a question card shows for its answers: none when the person gave them all. */
export function filledBy(...fills: readonly Filled<unknown>[]): "ai" | "site" | null {
  const filled = fills.filter((f) => f.fromSite);
  if (filled.length === 0) return null;
  return filled.some((f) => f.byAi) ? "ai" : "site";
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
export const LANGUAGE_PICKS = ["English", "Hindi", "Tamil", "Marathi", "Bengali"] as const;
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

function pick<T>(
  saved: T | null | undefined,
  fromScan: T | null | undefined,
  empty: T,
  isEmpty: (v: T) => boolean,
  fromAi?: T | null,
  /** The step was saved before, so an empty answer is the person's own ("none of these"), not a gap. */
  answered = false,
): Filled<T> {
  if (saved !== null && saved !== undefined && (answered || !isEmpty(saved))) return { value: saved, fromSite: false };
  if (fromAi !== null && fromAi !== undefined && !isEmpty(fromAi)) return { value: fromAi, fromSite: true, byAi: true };
  if (fromScan !== null && fromScan !== undefined && !isEmpty(fromScan)) return { value: fromScan, fromSite: true };
  return { value: empty, fromSite: false };
}
const blank = (v: string) => !v.trim();
const none = (v: readonly unknown[]) => v.length === 0;

/**
 * The business step's answers: what the person saved, else what the AI team wrote, else what
 * the scan read. `markets` are the countries already added (they stay ticked); with none of
 * those, the business's own country (`home`) starts ticked. Once the step
 * was saved (it always saves the kind of business), a list saved empty stays empty: the
 * person removed every language or channel on purpose.
 */
export function businessPrefill(
  profile: Partial<Profile> | null | undefined,
  found: Found | null,
  markets: readonly string[] = [],
  ai: AiAnswers | null = null,
  /** The organization's own country: ticked when nothing else says where they sell. */
  home = "IN",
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
  const aiCountries = (ai?.countries ?? []).filter((code) => COUNTRIES.some((c) => c.code === code));
  const aiModels = (ai?.business_models ?? []).filter((m): m is BusinessModel => (BUSINESS_MODELS as readonly string[]).includes(m));
  const countries: Filled<string[]> = markets.length
    ? { value: [...markets], fromSite: false }
    : aiCountries.length
      ? { value: aiCountries, fromSite: true, byAi: true }
      : scanCountries.length
        ? { value: scanCountries, fromSite: true }
        : { value: [home], fromSite: false };
  const answered = Boolean(profile?.business_category?.trim());
  const languages = pick(profile?.languages, scanLanguages, ["English"], none, ai?.languages, answered);
  return {
    business_category: pick(profile?.business_category, kind?.kind, "", blank, ai?.business_category),
    industry: pick(profile?.industry, kind?.industry, "", blank, ai?.industry),
    products_and_services_summary: pick(
      profile?.products_and_services_summary,
      sellsOf(found),
      "",
      blank,
      ai?.products_and_services_summary,
    ),
    business_models: pick(profile?.business_models, scanModels, [], none, aiModels, answered),
    countries,
    languages,
    sales_channels: pick(profile?.sales_channels, scanChannels, [], none, ai?.sales_channels, answered),
    unique_selling_propositions: pick(profile?.unique_selling_propositions, [], [], none, ai?.unique_selling_propositions, answered),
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
 * known". With no website read (and so no AI answers) it suggests nothing: the step then says
 * nothing about the site, and nothing is ticked without the person choosing it. The person picks;
 * nothing is created until they save.
 */
export function suggestedGoals(found: Found | null, models: readonly string[], ai: AiAnswers | null = null): string[] {
  if (!found && !ai) return [];
  const picked = (ai?.goals ?? []).filter((g) => QUICK_GOALS.some((q) => q.name === g));
  if (picked.length) return picked;
  const out: string[] = [];
  if (found?.products.length || models.some((m) => m === "b2c" || m === "d2c")) out.push("More sales");
  if (found?.socials.some((s) => s.platform === "whatsapp") || models.includes("b2b") || models.includes("services")) {
    out.push("More enquiries");
  }
  out.push("Get better known");
  return out.filter((g) => QUICK_GOALS.some((q) => q.name === g));
}

/**
 * The AI team's competitor ideas that are not on the list yet (matched by name or website), to
 * offer as one-tap chips. They are ideas from what it knows of the market, not facts.
 */
export function competitorIdeas(
  ai: AiAnswers | null,
  existing: readonly { name: string; website?: string | null }[],
): AiAnswers["competitors"] {
  const host = (v: string | null | undefined) =>
    (v ?? "").toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").split("/")[0] ?? "";
  const names = new Set(existing.map((c) => c.name.trim().toLowerCase()));
  const hosts = new Set(existing.map((c) => host(c.website)).filter(Boolean));
  return (ai?.competitors ?? []).filter((c) => !names.has(c.name.trim().toLowerCase()) && !(c.domain && hosts.has(host(c.domain))));
}

/** The 3D picture and glow of each way of selling, on the business step's tiles. */
export const MODEL_PICTURE: Record<BusinessModel, { art: ArtName; glow: "emerald" | "gold" | "blue" | "rose" | "violet"; label: string; hint: string }> = {
  b2c: { art: "users", glow: "emerald", label: "People", hint: "Consumers (B2C)" },
  b2b: { art: "building", glow: "blue", label: "Businesses", hint: "Other companies (B2B)" },
  d2c: { art: "shopping-bag", glow: "gold", label: "My own brand", hint: "Direct to buyers (D2C)" },
  saas: { art: "smartphone", glow: "violet", label: "Software", hint: "Subscriptions (SaaS)" },
  marketplace: { art: "package", glow: "gold", label: "Marketplace", hint: "Many sellers, one place" },
  services: { art: "handshake", glow: "rose", label: "Services", hint: "Time and expertise" },
  other: { art: "sparkles", glow: "emerald", label: "Something else", hint: "None of these" },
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

/**
 * The slider's stops and where it starts. A saved answer that is none of the stops (the main
 * market changed to another currency, or it was written on Company profile) is kept as a stop
 * of its own, so the slider shows it and saving again does not wipe it.
 */
export function spendChoice(currency: string, saved: string | null | undefined): { stops: { value: string; label: string }[]; index: number } {
  const stops = spendStops(currency);
  const answer = saved?.trim() ?? "";
  if (!answer) return { stops, index: 0 };
  const at = stops.findIndex((s) => s.value === answer);
  if (at !== -1) return { stops, index: at };
  const label = answer.replace(/^About /, "").replace(/ a month$/, "");
  return { stops: [stops[0]!, { value: answer, label }, ...stops.slice(1)], index: 1 };
}

type SiteRead = Schemas["ResearchSiteReadOut"];

/** After this long still waiting to reach the site, the reading screen says so. */
export const SLOW_READ_MS = 90_000;

/**
 * The reading screen's first line: the site counts as found only once a page came back (the
 * read moved on to reading, or listed or fetched a page). `slow` while it is still trying to
 * reach the site after SLOW_READ_MS: an unreachable site is retried for several minutes.
 */
export function readingStart(read: SiteRead | null, now: Date): { found: boolean; slow: boolean } {
  if (!read) return { found: false, slow: false };
  const p = read.pages;
  const found = read.status !== "requested" || (read.pages_listed ?? 0) > 0 || p.captured + p.refused + p.failed > 0;
  const slow = !found && now.getTime() - new Date(read.created_at).getTime() > SLOW_READ_MS;
  return { found, slow };
}
