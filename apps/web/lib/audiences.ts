export const JOURNEY_STAGES = ["awareness", "consideration", "conversion", "retention", "advocacy"] as const;

/**
 * The definition keys the API accepts (mos.audience.guard.ALLOWED_KEYS). Sensitive personal
 * attributes are not offered and the API refuses them anyway.
 */
export const AUDIENCE_FIELDS = [
  { key: "geographies", label: "Places", hint: "Comma separated, e.g. Mumbai, Pune", list: true },
  { key: "age_range", label: "Age range", hint: "e.g. 25-40", list: false },
  { key: "languages", label: "Languages", hint: "e.g. Hindi, English", list: true },
  { key: "interests", label: "Interests", hint: "e.g. weekend trips, cricket", list: true },
  { key: "needs", label: "Needs", hint: "What they are trying to get done", list: true },
  { key: "pain_points", label: "Pain points", hint: "What gets in their way", list: true },
  { key: "preferred_channels", label: "Preferred channels", hint: "e.g. Instagram, WhatsApp", list: true },
  { key: "price_sensitivity", label: "Price sensitivity", hint: "e.g. high", list: false },
  { key: "occupations", label: "Occupations", hint: "e.g. founders, students", list: true },
  { key: "notes", label: "Notes", hint: "Anything else", list: false },
] as const;

export type Definition = Record<string, string | string[]>;

/** Builds the definition from form values, leaving out empty fields. */
export function buildDefinition(get: (key: string) => string): Definition {
  const out: Definition = {};
  for (const field of AUDIENCE_FIELDS) {
    const value = get(field.key).trim();
    if (!value) continue;
    out[field.key] = field.list
      ? value
          .split(",")
          .map((v) => v.trim())
          .filter(Boolean)
      : value;
  }
  return out;
}

export function fieldValue(definition: Record<string, unknown>, key: string): string {
  const value = definition[key];
  if (value === undefined || value === null) return "";
  return Array.isArray(value) ? value.join(", ") : typeof value === "object" ? JSON.stringify(value) : String(value);
}
