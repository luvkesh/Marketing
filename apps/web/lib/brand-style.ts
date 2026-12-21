import type { Schemas } from "@mos/api-client";

import type { ArtName } from "@/lib/art";

export type BrandStyle = Schemas["BrandStyle"];
export type Tier = NonNullable<BrandStyle["tier"]>;
export type Trait = NonNullable<BrandStyle["traits"]>[number];

/** Where a brand can sit, in the API's order (mos.brand.style.TIERS), with what it means. */
export const TIERS: readonly { value: Tier; label: string; hint: string; art: ArtName }[] = [
  { value: "ultra_luxury", label: "Ultra luxury", hint: "Quiet, rare, never on sale", art: "star" },
  { value: "luxury", label: "Luxury", hint: "Refined, crafted, unhurried", art: "sparkles" },
  { value: "premium", label: "Premium", hint: "Polished, quality first", art: "badge-check" },
  { value: "mid_market", label: "Mid-market", hint: "Friendly quality and value", art: "handshake" },
  { value: "value", label: "Value for money", hint: "Smart choice, clear worth", art: "coins" },
  { value: "budget", label: "Budget friendly", hint: "Bold prices and savings", art: "receipt" },
];

/** Personality traits (mos.brand.schemas.BrandTrait), at most `MAX_TRAITS`. */
export const TRAITS: readonly { value: Trait; label: string; emoji: string }[] = [
  { value: "youthful", label: "Youthful", emoji: "⚡" },
  { value: "modern", label: "Modern", emoji: "✨" },
  { value: "cool", label: "Cool", emoji: "😎" },
  { value: "classic", label: "Classic", emoji: "🎩" },
  { value: "playful", label: "Playful", emoji: "🎈" },
  { value: "bold", label: "Bold", emoji: "🔥" },
  { value: "calm", label: "Calm", emoji: "🌿" },
  { value: "warm", label: "Warm", emoji: "☀️" },
  { value: "expert", label: "Expert", emoji: "🎓" },
  { value: "elegant", label: "Elegant", emoji: "🦢" },
  { value: "rebellious", label: "Rebellious", emoji: "🤘" },
  { value: "minimal", label: "Minimal", emoji: "⚪" },
  { value: "family", label: "Family", emoji: "🏡" },
  { value: "sporty", label: "Sporty", emoji: "🏃" },
  { value: "eco", label: "Eco-minded", emoji: "🌍" },
  { value: "quirky", label: "Quirky", emoji: "🦄" },
  { value: "local", label: "Local", emoji: "📍" },
  { value: "global", label: "Global", emoji: "✈️" },
];
export const MAX_TRAITS = 5;

const TIER_VALUES = new Set<string>(TIERS.map((t) => t.value));
const TRAIT_VALUES = new Set<string>(TRAITS.map((t) => t.value));

/** The style from the form, or an error to show. Unknown values are dropped. */
export function styleFromForm(form: FormData): { style: BrandStyle } | { error: string } {
  const tier = String(form.get("tier") ?? "");
  const traits = [...new Set(form.getAll("traits").map(String))].filter((t) => TRAIT_VALUES.has(t)) as Trait[];
  if (traits.length > MAX_TRAITS) return { error: `Pick at most ${MAX_TRAITS} personality words.` };
  const words = (key: string) => {
    const v = String(form.get(key) ?? "").trim();
    return v ? v : null;
  };
  const never = form
    .getAll("never")
    .map((v) => String(v).trim())
    .filter(Boolean)
    .slice(0, 10);
  return {
    style: {
      tier: TIER_VALUES.has(tier) ? (tier as Tier) : null,
      traits,
      in_their_words: words("in_their_words"),
      picture_look: words("picture_look"),
      never,
    },
  };
}

/** Customer group roles (definition key `role`, mos.audience.guard.ROLES). */
export const ROLE_LABEL: Record<string, string> = {
  core: "Main customers",
  niche: "Niche customers",
};
