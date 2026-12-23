/**
 * Brand languages and market versions in plain words (mos.languages). The codes are BCP 47
 * as the API keeps them; people see the language's own name beside its English one.
 */

/** The brand languages the API takes (mos.languages.models.LANGUAGES), Indian ones first. */
export const BRAND_LANGUAGES: readonly { code: string; name: string; own: string }[] = [
  { code: "en-IN", name: "English", own: "English" },
  { code: "hi-IN", name: "Hindi", own: "हिन्दी" },
  { code: "bn-IN", name: "Bengali", own: "বাংলা" },
  { code: "mr-IN", name: "Marathi", own: "मराठी" },
  { code: "te-IN", name: "Telugu", own: "తెలుగు" },
  { code: "ta-IN", name: "Tamil", own: "தமிழ்" },
  { code: "gu-IN", name: "Gujarati", own: "ગુજરાતી" },
  { code: "kn-IN", name: "Kannada", own: "ಕನ್ನಡ" },
  { code: "ml-IN", name: "Malayalam", own: "മലയാളം" },
  { code: "pa-IN", name: "Punjabi", own: "ਪੰਜਾਬੀ" },
  { code: "or-IN", name: "Odia", own: "ଓଡ଼ିଆ" },
  { code: "as-IN", name: "Assamese", own: "অসমীয়া" },
  { code: "ur-IN", name: "Urdu", own: "اردو" },
];

/** "Tamil (தமிழ்)"; the code itself for one the app does not know (older markets). */
export function languageLabel(code: string): string {
  const l = BRAND_LANGUAGES.find((x) => x.code === code);
  if (!l) return code;
  return l.own === l.name ? l.name : `${l.name} (${l.own})`;
}

/** Right-to-left scripts, so a version's text box reads the right way. */
export const isRtl = (code: string): boolean => code.startsWith("ur-");

/** Glossary lines "Skyways - brand name" as terms; one per line, the note after a dash. */
export function glossaryOf(raw: string): { term: string; note: string | null }[] {
  const out = new Map<string, { term: string; note: string | null }>();
  for (const line of raw.split("\n")) {
    const [term = "", ...rest] = line.split(/\s+[-–—]\s+/);
    const t = term.trim();
    if (t && !out.has(t)) out.set(t, { term: t, note: rest.join(" - ").trim() || null });
  }
  return [...out.values()];
}

export const glossaryText = (terms: readonly { term: string; note?: string | null }[]): string =>
  terms.map((t) => (t.note ? `${t.term} - ${t.note}` : t.term)).join("\n");

/** Each check of a version in plain words (mos.languages.service). */
export const CHECK_WORDS: Record<string, string> = {
  "fields_match@1": "Same parts as the original",
  "format_limits@1": "Fits the post's length limits",
  "glossary_kept@1": "Brand words kept as written",
  "figures_kept@1": "Numbers and dates unchanged",
  "prices_set@1": "Prices in the market's currency",
};

/** "Tamil Nadu (IN)" or the country's name for a market with no region. */
export function marketName(m: { country: string; region: string }, countryName: (c: string) => string): string {
  return m.region ? `${m.region}, ${countryName(m.country)}` : countryName(m.country);
}

/**
 * Language names as setup's chips post them ("English", "hindi") as the codes Languages and
 * markets keeps ("en-IN", "hi-IN"), each once. Names the app cannot write in are left out.
 */
export function languageCodesOf(names: readonly string[]): string[] {
  const codes = names
    .map((n) => n.trim().toLocaleLowerCase())
    .map((n) => BRAND_LANGUAGES.find((l) => l.name.toLocaleLowerCase() === n || l.own.toLocaleLowerCase() === n)?.code)
    .filter((c): c is string => Boolean(c));
  return [...new Set(codes)];
}

/** The names in `names` the app cannot write in ("French"), each once, as typed. */
export function languagesNotWritten(names: readonly string[]): string[] {
  const out: string[] = [];
  for (const n of names) {
    const t = n.trim();
    if (t && languageCodesOf([t]).length === 0 && !out.some((o) => o.toLocaleLowerCase() === t.toLocaleLowerCase())) out.push(t);
  }
  return out;
}

/**
 * Languages and markets' list after setup's business step: exactly the languages picked there
 * (setup shows that list, so removing one there removes it here too). The main language stays
 * if it is still picked, else English, else the first picked. Null when nothing the app can
 * write in was picked: the setting keeps at least one language, so it is left as it is.
 */
export function languagesFromSetup(
  picked: readonly string[],
  mainNow: string | null | undefined,
): { languages: string[]; main_language: string } | null {
  const codes = languageCodesOf(picked);
  if (codes.length === 0) return null;
  const main = mainNow && codes.includes(mainNow) ? mainNow : codes.includes("en-IN") ? "en-IN" : codes[0]!;
  return { languages: codes, main_language: main };
}

/** "French" / "French and Klingon" / "A, B and C". */
export function andList(items: readonly string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

/** The note setup shows when it could not add some typed languages. Null when there are none. */
export function notWrittenNotice(raw: string | string[] | undefined): string | null {
  const v = Array.isArray(raw) ? raw[0] : raw;
  const names = languagesNotWritten((v ?? "").split(",").map((s) => s.slice(0, 60))).slice(0, 5);
  if (!names.length) return null;
  return `Your AI team can't write in ${andList(names)} yet, so ${names.length === 1 ? "it was" : "they were"} not added to your languages. The rest of your answers were saved.`;
}

/** Typed names as the app's own names ("hindi" → "Hindi"), each once; names it cannot write in are left out. */
export function languageNamesOf(names: readonly string[]): string[] {
  return languageCodesOf(names).map((c) => BRAND_LANGUAGES.find((l) => l.code === c)!.name);
}
