"use client";

import { Button, Input, Select } from "@mos/ui";
import { MapPin, Plus, X } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";

import { countryChoices, countryName } from "@/lib/countries";
import { RESTORE_EVENT } from "@/lib/form-resume";
import { indiaRegions, MAX_CITY, parsePlace, placeLabel, placesProblem } from "@/lib/places";

/** The places that are inside `country`: a market outside India keeps no Indian states or cities. */
export function placesIn(codes: readonly string[], country: string): string[] {
  const c = country.toUpperCase();
  return codes.filter((code) => {
    const upper = code.toUpperCase();
    return upper === c || upper.startsWith(`${c}-`);
  });
}

type Focusable = { focus: () => void };
type ChipRow = {
  nextElementSibling: { querySelector: (s: string) => Focusable | null } | null;
  previousElementSibling: { querySelector: (s: string) => Focusable | null } | null;
};

/**
 * Where focus goes when a place is removed, so it stays in the list: the next place's
 * remove button, else the one before, else "Add place".
 */
export function focusAfterRemoving(row: ChipRow | null, addPlace: Focusable | null | undefined): Focusable | null {
  return (
    row?.nextElementSibling?.querySelector("button.mos-chip-remove") ??
    row?.previousElementSibling?.querySelector("button.mos-chip-remove") ??
    addPlace ??
    null
  );
}

/**
 * Where ads are shown, picked by name: countries, Indian states and cities in a state.
 * Posts one hidden field, `name`, with the place codes comma separated (the API reads
 * mos.core.places codes). A place inside another chosen one is refused here and by the API.
 *
 * `country` is where the business works: it is the place picked to start with and the
 * country offered first, so a business outside India never targets India by default.
 * States and cities are listed for India only. With `countryField`, the picker follows
 * that field of its form (a market's Country): outside India it holds no states or cities.
 */
export function PlacePicker({
  name,
  legend,
  country: home = "IN",
  defaultValues,
  hint,
  kinds = ["country", "region", "city"],
  countryField,
}: {
  name: string;
  legend: string;
  /** The business's country (ISO 3166-1 alpha-2). */
  country?: string;
  /** The places picked to start with; the whole of `country` when left out. */
  defaultValues?: readonly string[];
  hint?: string;
  /** Which kinds of place may be added (a market's places are inside its country). */
  kinds?: readonly ("country" | "region" | "city")[];
  /** The name of a country field in the same form whose country the places must be in. */
  countryField?: string;
}) {
  const id = useId();
  const nameOf = (c: string) => countryName(c, "en-IN");
  const starting = defaultValues ?? [home];
  const [codes, setCodes] = useState<string[]>(() => [...new Set(starting.filter(Boolean))]);
  // Indian states and cities are the only ones listed, so elsewhere a country is the place.
  const firstKind = kinds.includes("region") && (home === "IN" || !kinds.includes("country")) ? "region" : (kinds[0] ?? "country");
  const [kind, setKind] = useState<"country" | "region" | "city">(firstKind);
  const [country, setCountry] = useState(home);
  // The country the form's own country field is on, when the picker follows one.
  const [within, setWithin] = useState<string | null>(null);
  const [region, setRegion] = useState("IN-MH");
  const [city, setCity] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  // Said to a screen reader after a place is added or removed.
  const [said, setSaid] = useState("");
  const chips = useRef<HTMLUListElement>(null);
  const kindSelect = useRef<HTMLSelectElement>(null);
  const countries = useMemo(
    () => countryChoices(home).map((c) => [c, countryName(c, "en-IN")] as const).sort((a, b) => a[1].localeCompare(b[1])),
    [home],
  );
  const regions = useMemo(() => indiaRegions(), []);
  // A form that resets after saving (ActionForm's resetOnSuccess) starts this over too.
  const box = useRef<HTMLFieldSetElement>(null);
  const first = useRef(starting);
  const hidden = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const form = box.current?.form;
    if (!form) return;
    const reset = () => {
      setCodes([...new Set(first.current.filter(Boolean))]);
      setCity("");
      setProblem(null);
    };
    form.addEventListener("reset", reset);
    // A market's places are inside its country: a country other than India drops them.
    const found = countryField ? form.elements.namedItem(countryField) : null;
    const field = found instanceof HTMLSelectElement || found instanceof HTMLInputElement ? found : null;
    const follow = () => {
      if (!field) return;
      const value = field.value.toUpperCase();
      setWithin(value);
      if (value !== "IN") {
        setCodes((list) => placesIn(list, value));
        setProblem(null);
      }
    };
    follow();
    field?.addEventListener("change", follow);
    // After a reset the field is back on its first country.
    const afterReset = () => setTimeout(follow, 0);
    form.addEventListener("reset", afterReset);
    // What was picked comes back after the page reloaded (ActionForm, lib/form-resume.ts).
    const input = hidden.current;
    const restore = (event: Event) => {
      const value = (event as CustomEvent<string[]>).detail?.[0] ?? "";
      setCodes([...new Set(value.split(",").map((c) => c.trim()).filter(Boolean))]);
    };
    input?.addEventListener(RESTORE_EVENT, restore);
    return () => {
      form.removeEventListener("reset", reset);
      form.removeEventListener("reset", afterReset);
      field?.removeEventListener("change", follow);
      input?.removeEventListener(RESTORE_EVENT, restore);
    };
  }, [countryField]);

  const add = () => {
    const code = kind === "country" ? country : kind === "region" ? region : `${region}/${city.trim()}`;
    const place = parsePlace(code);
    if ("error" in place) return setProblem(place.error);
    if (codes.some((c) => c.toLowerCase() === place.code.toLowerCase())) return setProblem(`${placeLabel(place.code, nameOf)} is already picked.`);
    const next = [...codes, place.code];
    const wrong = placesProblem(next, nameOf);
    if (wrong) return setProblem(wrong);
    setProblem(null);
    setCodes(next);
    setSaid(`${placeLabel(place.code, nameOf)} added`);
    if (kind === "city") setCity("");
  };

  return (
    <fieldset ref={box} className="flex min-w-0 flex-col gap-2" data-testid="place-picker">
      <legend id={`${id}-legend`} className="mb-1 text-[0.8125rem] font-medium text-fg">
        {legend}
      </legend>
      <input ref={hidden} type="hidden" name={name} value={codes.join(", ")} data-restores="1" />
      <ul ref={chips} className="mos-chips" aria-labelledby={`${id}-legend`}>
        {codes.map((c, i) => (
          <li key={c} className="mos-chip" data-on="">
            <MapPin aria-hidden="true" className="size-3.5" />
            {placeLabel(c, nameOf)}
            <button
              type="button"
              className="mos-chip-remove"
              aria-label={`Remove ${placeLabel(c, nameOf)}`}
              data-chip-remove={i}
              onClick={() => {
                const rest = codes.filter((x) => x !== c);
                setCodes(rest);
                setSaid(`${placeLabel(c, nameOf)} removed`);
                // The pressed button goes with its chip: focus the next chip's, else the picker.
                const next = Math.min(i, rest.length - 1);
                requestAnimationFrame(() => {
                  const target = next >= 0 ? chips.current?.querySelector<HTMLElement>(`[data-chip-remove="${next}"]`) : null;
                  (target ?? kindSelect.current)?.focus();
                });
              }}
            >
              <X aria-hidden="true" className="size-3.5" />
            </button>
          </li>
        ))}
        {codes.length === 0 ? <li className="text-[0.8125rem] text-fg-muted">No places yet.</li> : null}
      </ul>
      <p className="sr-only" aria-live="polite">
        {said}
      </p>
      {within !== null && within !== "IN" && !kinds.includes("country") ? (
        <p className="text-[0.8125rem] text-fg-muted" data-testid="places-whole-country">
          States and cities can be picked for India only, so this market covers all of {nameOf(within)}.
        </p>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          <Select ref={kindSelect} aria-label="Kind of place" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)} className="w-auto max-w-full min-w-0">
            {kinds.includes("country") ? <option value="country">A country</option> : null}
            {kinds.includes("region") ? <option value="region">A state in India</option> : null}
            {kinds.includes("city") ? <option value="city">A city in India</option> : null}
          </Select>
          {kind === "country" ? (
            <Select aria-label="Country" value={country} onChange={(e) => setCountry(e.target.value)} className="w-auto max-w-full min-w-0">
              {countries.map(([c, n]) => (
                <option key={c} value={c}>
                  {n}
                </option>
              ))}
            </Select>
          ) : (
            <Select aria-label="State" value={region} onChange={(e) => setRegion(e.target.value)} className="w-auto max-w-full min-w-0">
              {regions.map(([c, n]) => (
                <option key={c} value={c}>
                  {n}
                </option>
              ))}
            </Select>
          )}
          {kind === "city" ? (
            <Input
              aria-label="City"
              value={city}
              maxLength={MAX_CITY}
              placeholder="City, such as Pune"
              onChange={(e) => setCity(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  add();
                }
              }}
              className="w-44"
            />
          ) : null}
          <Button data-add-place="" type="button" variant="secondary" onClick={add}>
            <Plus aria-hidden="true" className="size-4" />
            Add place
          </Button>
        </div>
      )}
      {problem ? (
        <p role="alert" className="text-[0.8125rem] text-danger">
          {problem}
        </p>
      ) : hint && (within === null || within === "IN" || kinds.includes("country")) ? (
        <p className="text-[0.75rem] text-fg-muted">{hint}</p>
      ) : null}
    </fieldset>
  );
}
