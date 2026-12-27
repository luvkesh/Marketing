import { Languages } from "lucide-react";

/** Languages ads can be shown to (ISO 639-1), Indian ones first. */
export const AD_LANGUAGES: readonly [string, string][] = [
  ["en", "English"],
  ["hi", "Hindi"],
  ["bn", "Bengali"],
  ["mr", "Marathi"],
  ["te", "Telugu"],
  ["ta", "Tamil"],
  ["gu", "Gujarati"],
  ["kn", "Kannada"],
  ["ml", "Malayalam"],
  ["pa", "Punjabi"],
  ["or", "Odia"],
  ["as", "Assamese"],
  ["ur", "Urdu"],
  ["ar", "Arabic"],
];

/**
 * Tick the languages people speak, as chips (css/setup.css `mos-chip`). Posts one `name`
 * field per ticked language; a language already chosen that is not in the list stays.
 */
export function LanguageChips({ name, legend, defaultValues = [] }: { name: string; legend: string; defaultValues?: readonly string[] }) {
  const known = new Set(AD_LANGUAGES.map(([c]) => c));
  const extra = defaultValues.filter((c) => !known.has(c)).map((c) => [c, c] as [string, string]);
  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 flex items-center gap-1.5 text-[0.8125rem] font-medium text-fg">
        <Languages aria-hidden="true" className="size-4" />
        {legend}
      </legend>
      <div className="mos-chips">
        {[...AD_LANGUAGES, ...extra].map(([code, label]) => (
          <label key={code} className="mos-chip">
            <input type="checkbox" name={name} value={code} defaultChecked={defaultValues.includes(code)} />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
