/**
 * The Company profile form as a profile version. The API saves the body whole, so every
 * field the form does not show is carried from the current version: leaving one out wiped
 * it (the website and Instagram name given at the start of setup were lost on each save).
 */
import type { Schemas } from "@mos/api-client";

import { csv, lines, optional } from "./form";
import { BRAND_LANGUAGES } from "./languages";

type Profile = Schemas["CompanyProfileContent"];
type BusinessModel = NonNullable<Profile["business_models"]>[number];

/**
 * Each profile field and where its value comes from on a save. A field added to the API's
 * profile fails the type check here until it is given one, so none is dropped by accident.
 * `brand_style` is left out on purpose: the API keeps it (it is saved on its own page).
 */
export const PROFILE_FIELD_SOURCE: Record<Exclude<keyof Profile, "brand_style">, "form" | "kept" | "languages"> = {
  legal_identity: "form",
  postal_address: "form",
  industry: "form",
  business_category: "form",
  business_models: "form",
  products_and_services_summary: "form",
  sales_channels: "form",
  unique_selling_propositions: "form",
  strengths: "form",
  weaknesses: "form",
  business_objectives_summary: "form",
  marketing_history: "form",
  marketing_budget_summary: "form",
  // Given in setup, not shown on this form.
  website: "kept",
  instagram: "kept",
  seasonality: "kept",
  existing_marketing_assets: "kept",
  // Chosen under Languages and markets; the profile keeps their names for the AI team.
  languages: "languages",
};

/** Each value once, in the order typed ("Hindi, Hindi" is one). Case is kept, matched loosely. */
export function unique(values: readonly string[]): string[] {
  const seen = new Set<string>();
  return values.filter((v) => {
    const key = v.toLocaleLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/** Language codes from Languages and markets ("hi-IN") as the names the profile keeps ("Hindi"). */
export function languageNames(codes: readonly string[]): string[] {
  return unique(codes.map((c) => BRAND_LANGUAGES.find((l) => l.code === c)?.name ?? c));
}

/**
 * The profile to save from the form. `languages` is what Languages and markets has (codes),
 * or null when nothing is chosen there yet: then the profile's own list is kept.
 */
export function profileFromForm(previous: Profile | undefined, form: FormData, languages: readonly string[] | null): Profile {
  return {
    website: previous?.website ?? null,
    instagram: previous?.instagram ?? null,
    seasonality: previous?.seasonality ?? [],
    existing_marketing_assets: previous?.existing_marketing_assets ?? [],
    languages: languages ? languageNames(languages) : (previous?.languages ?? []),
    legal_identity: optional(form, "legal_identity"),
    postal_address: optional(form, "postal_address"),
    industry: optional(form, "industry"),
    business_category: optional(form, "business_category"),
    business_models: unique(form.getAll("business_models").map(String)) as BusinessModel[],
    products_and_services_summary: optional(form, "products_and_services_summary"),
    sales_channels: unique(csv(form, "sales_channels")),
    unique_selling_propositions: unique(lines(form, "unique_selling_propositions")),
    strengths: unique(lines(form, "strengths")),
    weaknesses: unique(lines(form, "weaknesses")),
    business_objectives_summary: optional(form, "business_objectives_summary"),
    marketing_history: optional(form, "marketing_history"),
    marketing_budget_summary: optional(form, "marketing_budget_summary"),
  };
}
