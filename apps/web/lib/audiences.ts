export const JOURNEY_STAGES = ["awareness", "consideration", "conversion", "retention", "advocacy"] as const;

/** Where a group is on the way to buying, in words (the marketing term in brackets). */
export const JOURNEY_LABEL: Record<(typeof JOURNEY_STAGES)[number], string> = {
  awareness: "Just finding out about you (awareness)",
  consideration: "Comparing options (consideration)",
  conversion: "Ready to buy (conversion)",
  retention: "Already a customer (retention)",
  advocacy: "Recommends you (advocacy)",
};

/** The fields shown before "more": the rest wait behind one click. */
export const FIRST_FIELDS = new Set(["geographies", "needs", "how_to_speak", "make_them_feel", "notes"]);

/**
 * The definition keys the API accepts (mos.audience.guard.ALLOWED_KEYS). Sensitive personal
 * attributes are not offered and the API refuses them anyway.
 */
export const AUDIENCE_FIELDS = [
  { key: "geographies", label: "Places", hint: "Separate with commas, e.g. Mumbai, Pune", list: true },
  { key: "age_range", label: "Age range", hint: "e.g. 25-40", list: false },
  { key: "languages", label: "Languages", hint: "e.g. Hindi, English", list: true },
  { key: "interests", label: "Interests", hint: "e.g. weekend trips, cricket", list: true },
  { key: "needs", label: "Needs", hint: "What they are trying to get done", list: true },
  { key: "pain_points", label: "Problems they have", hint: "What gets in their way", list: true },
  { key: "preferred_channels", label: "Where they spend time", hint: "e.g. Instagram, WhatsApp", list: true },
  { key: "price_sensitivity", label: "How much price matters", hint: "e.g. a lot", list: false },
  { key: "occupations", label: "Occupations", hint: "e.g. founders, students", list: true },
  { key: "how_to_speak", label: "How to speak to them", hint: "e.g. short, upbeat, a little cheeky", list: false },
  { key: "how_to_show", label: "How to show them in pictures", hint: "e.g. friends training together", list: false },
  { key: "make_them_feel", label: "How they should feel", hint: "e.g. younger and stronger", list: false },
  { key: "notes", label: "Notes", hint: "Anything else", list: false },
] as const;

export type Definition = Record<string, string | string[]>;

/** Builds the definition from form values, leaving out empty fields. */
export function buildDefinition(get: (key: string) => string): Definition {
  const out: Definition = {};
  const role = get("role").trim();
  if (role === "core" || role === "niche") out.role = role;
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

const PATH_LABELS: Record<string, string> = { name: "Name", description: "Description", journey_stage: "Stage" };

/**
 * Where the API found a sensitive detail ("definition.needs[0]", "name"), as the form names
 * the field ("Needs", "Name"), so the person knows what to change.
 */
export function fieldLabelOf(path: string): string {
  const key = path.replace(/^definition\./, "").replace(/\[\d+\]$/, "");
  return PATH_LABELS[key] ?? AUDIENCE_FIELDS.find((f) => f.key === key)?.label ?? "A field";
}

/** One sensitive-attribute finding of the API, in plain words. */
export function sensitiveLine(d: { path?: unknown; match?: unknown; category?: unknown }): string {
  const field = fieldLabelOf(String(d.path ?? ""));
  if (d.category === "unknown_attribute") return `${field}: this is not a detail a customer group can have.`;
  if (d.category === "unknown_role") return "Main or niche: choose one of the two.";
  const what = String(d.category ?? "a sensitive detail").replaceAll("_", " ");
  return `${field}: "${String(d.match ?? "")}" is about ${what}. Leave it out.`;
}
