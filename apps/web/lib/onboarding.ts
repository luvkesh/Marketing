/**
 * The guided setup a new business walks through after creating its organization
 * (backlog 1.4.6): a few short steps, each saved through the same APIs as the full pages,
 * so nothing here is a second copy of the data. Whether a step is done is read from that
 * data, never stored apart from it.
 */
import type { Schemas } from "@mos/api-client";

import type { Category } from "./objectives";
import { countryName, currencyOf } from "./countries";
import { todayIn } from "./when";

export type StepKey = "start" | "business" | "website" | "goals" | "competitors" | "ads" | "accounts" | "done";

export interface OnboardingStep {
  key: Exclude<StepKey, "done">;
  label: string;
  /** One line under the step's title, in plain words. */
  intro: string;
  /** Not every business has this (a business that runs no ads): left undone, it is not counted as left. */
  optional?: boolean;
}

export const STEPS: readonly OnboardingStep[] = [
  {
    key: "start",
    label: "Start here",
    intro: "Give us your website and Instagram. Your AI team reads them and fills in the next steps for you.",
  },
  {
    key: "business",
    label: "Your business",
    intro: "We filled this in from your website. Change anything that isn't quite right.",
  },
  {
    key: "website",
    label: "Your look",
    intro:
      "Your colours, fonts, logo, photos and products, as your website shows them. Tick what's right and we'll keep it. Nothing is saved until you do.",
  },
  {
    key: "goals",
    label: "Your goals",
    intro: "Pick what marketing should do for you. Exact targets can wait.",
  },
  {
    key: "competitors",
    label: "Your competitors",
    intro: "Name two or three. Your AI team watches them and finds where you can win.",
  },
  {
    key: "ads",
    label: "Your ads",
    intro:
      "If you advertise on Facebook, Instagram or Google, tell us which ad accounts are yours. Only the account numbers: you never share a password here, and the AI spends nothing until the accounts are connected and you set a budget.",
    optional: true,
  },
  {
    key: "accounts",
    label: "Connect your accounts",
    intro:
      "Connect the accounts the AI reads numbers from and, only with your permission, posts to. You sign in on each platform's own page: this app never asks for your passwords.",
  },
];

export function stepOf(value: string | undefined): StepKey {
  if (value === "done") return "done";
  return STEPS.find((s) => s.key === value)?.key ?? "start";
}

/** The step after `key`, or "done" after the last. */
export function nextStep(key: StepKey): StepKey {
  const at = STEPS.findIndex((s) => s.key === key);
  return at === -1 || at === STEPS.length - 1 ? "done" : STEPS[at + 1]!.key;
}

export function previousStep(key: StepKey): StepKey | null {
  if (key === "done") return STEPS[STEPS.length - 1]!.key;
  const at = STEPS.findIndex((s) => s.key === key);
  return at > 0 ? STEPS[at - 1]!.key : null;
}

export interface Progress {
  /** A website or Instagram page was given. */
  start: boolean;
  business: boolean;
  /** Something found on the website was kept, or there is nothing to read: only an Instagram page was given. */
  website: boolean;
  goals: boolean;
  competitors: boolean;
  ads: boolean;
  accounts: boolean;
}

/** The saved data setup's progress is read from (the same lists the setup page and Home load). */
export interface ProgressInput {
  profile: { content: Pick<Schemas["CompanyProfileContent"], "business_category" | "website" | "instagram"> } | null | undefined;
  objectives: readonly unknown[];
  competitors: readonly unknown[];
  adAccounts: readonly unknown[];
  /** Connected accounts; a practice (demo) one does not count as connected. */
  accounts: readonly { status: string; data_realm?: string | undefined }[];
  /** The latest website scan, if any. */
  scan?: { applied_at: string | null; status?: string | undefined } | null;
  /** The latest website read, if any: one that failed leaves nothing to take a look from. */
  read?: { status: string } | null;
}

/** A business that gave only its Instagram page has no website to take its look from. */
const noWebsite = (input: ProgressInput): boolean => !input.profile?.content.website && Boolean(input.profile?.content.instagram);

/**
 * The website could not be read (or nothing usable was on it): there is nothing to tick on
 * Your look, so the step is not held open. The person adds their look on Brand guidelines,
 * or tries another address.
 */
const lookUnreadable = (input: ProgressInput): boolean =>
  !input.scan?.applied_at &&
  Boolean(input.profile?.content.website) &&
  (input.read?.status === "failed" || (input.read?.status !== "requested" && input.read?.status !== "reading" && input.scan?.status === "failed"));

/** Why Your look needs nothing: no website, or one we could not read. */
export function lookNotNeeded(input: ProgressInput): "no_website" | "unreadable" | null {
  if (input.scan?.applied_at) return null;
  if (noWebsite(input)) return "no_website";
  return lookUnreadable(input) ? "unreadable" : null;
}

export function progressOf(input: ProgressInput): Progress {
  return {
    start: Boolean(input.profile?.content.website || input.profile?.content.instagram),
    business: Boolean(input.profile?.content.business_category),
    website: Boolean(input.scan?.applied_at) || noWebsite(input) || lookUnreadable(input),
    goals: input.objectives.length > 0,
    competitors: input.competitors.length > 0,
    ads: input.adAccounts.length > 0,
    // Only a real account: a practice one (data_realm demo) is for trying things out.
    accounts: input.accounts.some((a) => a.status === "connected" && a.data_realm !== "demo"),
  };
}

/** Steps still to do. An optional step left undone (no ad accounts) is not counted. */
export const stepsLeft = (progress: Progress): number => STEPS.filter((s) => !progress[s.key] && !s.optional).length;

/**
 * How a step stands: done; not needed (Your look for a business with no website, or one we
 * could not read); still to
 * do; or optional and not done (Your ads for a business that runs no ads).
 */
export type SetupStepState = "done" | "not_needed" | "todo" | "optional";

export interface SetupStepProgress {
  key: OnboardingStep["key"];
  label: string;
  state: SetupStepState;
  /** Done or not needed: nothing left to do on it. */
  done: boolean;
  optional: boolean;
}

export interface SetupProgress {
  /** Every step, in order. */
  steps: SetupStepProgress[];
  /** Steps still to do (optional ones left undone are not counted). */
  left: number;
  /** Steps that count: every step but the optional ones. "`left` of `total` steps left". */
  total: number;
  /** Where setup picks up: the first step still to do, or "done" (the summary) once none is left. */
  next: StepKey;
  /** At least one step was actually done (a "not needed" step does not count). */
  started: boolean;
}

/**
 * The guided setup's progress, one rule for every screen that shows it (the setup page and
 * Home). Read from the saved data only. Keep this signature stable: Home calls it.
 */
export function setupProgress(input: ProgressInput): SetupProgress {
  const progress = progressOf(input);
  const skipLook = lookNotNeeded(input) !== null;
  const steps = STEPS.map((s): SetupStepProgress => {
    const done = progress[s.key];
    const state: SetupStepState =
      s.key === "website" && skipLook ? "not_needed" : done ? "done" : s.optional ? "optional" : "todo";
    return { key: s.key, label: s.label, state, done, optional: Boolean(s.optional) };
  });
  return {
    steps,
    left: steps.filter((s) => s.state === "todo").length,
    total: steps.filter((s) => !s.optional).length,
    next: steps.find((s) => s.state === "todo")?.key ?? "done",
    started: steps.some((s) => s.state === "done"),
  };
}

// --- the business step --------------------------------------------------------------------------

type BusinessModel = NonNullable<Schemas["CompanyProfileContent"]["business_models"]>[number];

export const BUSINESS_MODELS: readonly BusinessModel[] = ["b2b", "b2c", "d2c", "saas", "marketplace", "services", "other"];

export const BUSINESS_MODEL_LABEL: Record<BusinessModel, string> = {
  b2b: "To businesses (B2B)",
  b2c: "To consumers (B2C)",
  d2c: "Own brand, direct to buyers (D2C)",
  saas: "Software subscription (SaaS)",
  marketplace: "Marketplace",
  services: "Services",
  other: "Other",
};

/** Countries offered as markets on the business step, with the currency each sells in. More
 * can be added, or stopped, on Languages and markets. */
export const COUNTRIES: readonly { code: string; name: string; currency: string }[] = [
  { code: "IN", name: "India", currency: "INR" },
  { code: "AE", name: "United Arab Emirates", currency: "AED" },
  { code: "SA", name: "Saudi Arabia", currency: "SAR" },
  { code: "QA", name: "Qatar", currency: "QAR" },
  { code: "OM", name: "Oman", currency: "OMR" },
  { code: "KW", name: "Kuwait", currency: "KWD" },
  { code: "BH", name: "Bahrain", currency: "BHD" },
  { code: "SG", name: "Singapore", currency: "SGD" },
  { code: "GB", name: "United Kingdom", currency: "GBP" },
  { code: "US", name: "United States", currency: "USD" },
  { code: "CA", name: "Canada", currency: "CAD" },
  { code: "AU", name: "Australia", currency: "AUD" },
];

/**
 * The countries setup offers: the common ones, with the business's own country added
 * when it is not among them (a business in Germany can tick Germany).
 */
export function setupCountries(home: string): readonly { code: string; name: string; currency: string }[] {
  const code = home.toUpperCase();
  const currency = currencyOf(code);
  if (COUNTRIES.some((c) => c.code === code) || !currency) return COUNTRIES;
  return [{ code, name: countryName(code, "en-IN"), currency }, ...COUNTRIES];
}

// --- the goals step -----------------------------------------------------------------------------

/** Common goals a business can tick; each becomes a goal for the next twelve months. */
export const QUICK_GOALS: readonly { name: string; category: Category; hint: string }[] = [
  { name: "More sales", category: "sales", hint: "More orders or bookings" },
  { name: "More enquiries", category: "lead_generation", hint: "More people asking for a quote or a call" },
  { name: "More website visitors", category: "website_traffic", hint: "More people finding your website" },
  { name: "Get better known", category: "brand_awareness", hint: "More people who know your name" },
  { name: "Show up in Google search", category: "search_visibility", hint: "Rank for what people search" },
  { name: "Keep customers coming back", category: "retention", hint: "More repeat buyers" },
  { name: "Launch something new", category: "product_launch", hint: "A new product or service" },
];

/**
 * The twelve months starting `today` on the brand's clock, as goal dates. Not the calendar year: a
 * business that signs up in December would get goals that end within days.
 */
export function nextTwelveMonths(today: Date, timeZone: string): { start: string; end: string } {
  const start = todayIn(timeZone, today);
  const [y, m, d] = start.split("-").map(Number) as [number, number, number];
  // The day before the same date next year (29 Feb rolls to 1 Mar, so its year ends 28 Feb).
  const end = new Date(Date.UTC(y + 1, m - 1, d) - 86_400_000).toISOString().slice(0, 10);
  return { start, end };
}

// --- the competitors step -----------------------------------------------------------------------

/**
 * "https://www.Example.com/flights?x=1" → "example.com". Returns null for what is not a
 * domain, so a typo is refused rather than stored.
 */
export function domainOf(value: string): string | null {
  let host = value.trim().toLowerCase();
  if (!host) return null;
  host = host.replace(/^[a-z][a-z0-9+.-]*:\/\//, "");
  host = host.split(/[/?#]/)[0] ?? "";
  if (host.includes("@") || host.includes(":")) return null;
  host = host.replace(/^www\./, "").replace(/\.$/, "");
  if (host.length > 253) return null;
  const label = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
  const parts = host.split(".");
  if (parts.length < 2 || !parts.every((p) => label.test(p))) return null;
  if (!/^[a-z]{2,}$/.test(parts[parts.length - 1]!)) return null;
  return host;
}

/**
 * Where a company's own logo is likely to be, tried in this order by `SiteLogo`: the logo its home
 * page declares (`declared`: for a saved competitor, `competitorLogoPath`), the icon a site gives
 * phones (180 px, sharp on a tile), then the tab icon every browser asks for. A bare
 * domain that lives on www. redirects there, and pictures follow redirects. Read straight
 * from the company's own website, never from a third-party icon service, so the list of
 * competitors goes nowhere else. Nothing for a value that is not a domain.
 */
export function logoSourcesOf(website: string | null | undefined, declared?: string): string[] {
  const domain = website ? domainOf(website) : null;
  if (!domain) return [];
  return [...(declared ? [declared] : []), `https://${domain}/apple-touch-icon.png`, `https://${domain}/favicon.ico`];
}

/** This app's address that redirects to the logo a saved competitor's home page declares. */
export function competitorLogoPath(org: string, brand: string, competitor: string): string {
  return `/o/${encodeURIComponent(org)}/b/${encodeURIComponent(brand)}/competitors/${encodeURIComponent(competitor)}/logo`;
}

/** "@acme.travel", "instagram.com/acme.travel/" → "acme.travel"; null if not a username. */
export function instagramHandleOf(value: string): string | null {
  let handle = value.trim();
  if (!handle) return null;
  handle = handle.replace(/^https?:\/\/(www\.)?instagram\.com\//i, "").replace(/^instagram\.com\//i, "");
  handle = handle.replace(/^@/, "").split(/[/?#]/)[0] ?? "";
  return /^[A-Za-z0-9._]{1,30}$/.test(handle) ? handle.toLowerCase() : null;
}

// --- the ads step -------------------------------------------------------------------------------

export type AdPlatform = "meta_ads" | "google_ads";

/** What each ad platform calls its IDs, and where a person finds them. One platform's words never show on the other's form. */
export type AdPlatformForm = {
  key: AdPlatform;
  label: string;
  /** The picture tile. */
  tile: string;
  tileHint: string;
  glow: "blue" | "gold";
  account: { label: string; placeholder: string; hint: string };
  manager: { label: string; placeholder: string; hint: string };
  nameHint: string;
  currencyHint: string;
  connects: string;
};

export const AD_PLATFORMS: readonly AdPlatformForm[] = [
  {
    key: "meta_ads",
    label: "Meta (Facebook and Instagram ads)",
    tile: "Facebook and Instagram",
    tileHint: "Meta ads",
    glow: "blue",
    account: {
      label: "Meta ad account ID",
      placeholder: "e.g. 1234567890123456",
      hint: "In Meta Ads Manager, the number next to the ad account's name. You can leave out \"act_\".",
    },
    manager: {
      label: "Business portfolio ID (optional)",
      placeholder: "e.g. 1234567890",
      hint: "In Meta Business Settings, under Business info.",
    },
    nameHint: "What you call it, e.g. Instagram ads.",
    currencyHint: "The currency set on the ad account in Meta Ads Manager.",
    connects: "This account connects through Meta's own sign-in (Facebook Login) once this app's Meta ads access is approved.",
  },
  {
    key: "google_ads",
    label: "Google Ads",
    tile: "Google",
    tileHint: "Google Ads",
    glow: "gold",
    account: {
      label: "Google Ads customer ID",
      placeholder: "e.g. 123-456-7890",
      hint: "The 10-digit number at the top of Google Ads, next to the account's name.",
    },
    manager: {
      label: "Manager account ID (optional)",
      placeholder: "e.g. 987-654-3210",
      hint: "Only if an agency or a manager account looks after this one. It has 10 digits too.",
    },
    nameHint: "What you call it, e.g. Search ads.",
    currencyHint: "The currency set on the account in Google Ads.",
    connects: "This account connects through Google's own sign-in once this app's Google Ads access is approved.",
  },
];

export const adPlatformForm = (key: string): AdPlatformForm =>
  AD_PLATFORMS.find((p) => p.key === key) ?? AD_PLATFORMS[0]!;

export const adPlatformLabel = (key: string): string =>
  key === "meta_ads" ? "Meta ads" : key === "google_ads" ? "Google Ads" : key;

/** "1234567890" → "123-456-7890" for Google Ads IDs; Meta IDs are shown as they are. */
export function adAccountShown(platform: string, ref: string): string {
  return platform === "google_ads" && /^\d{10}$/.test(ref) ? `${ref.slice(0, 3)}-${ref.slice(3, 6)}-${ref.slice(6)}` : ref;
}

/**
 * The monthly spend answer from the business step. A posted "" is "Not sure yet" and clears
 * the saved answer; only a form without the field at all keeps what was saved before.
 */
export function spendAnswer(form: FormData, saved: string | null | undefined): string | null {
  if (!form.has("marketing_budget_summary")) return saved ?? null;
  return String(form.get("marketing_budget_summary") ?? "").trim() || null;
}
