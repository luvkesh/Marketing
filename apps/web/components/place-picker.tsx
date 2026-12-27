"use client";

import { Button, Input, Select } from "@mos/ui";
import { MapPin, Plus, X } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";

import { countryName } from "@/lib/countries";
import { RESTORE_EVENT } from "@/lib/form-resume";
import { indiaRegions, MAX_CITY, parsePlace, placeCountries, placeLabel, placesProblem } from "@/lib/places";

/**
 * Where ads are shown, picked by name: countries, Indian states and cities in a state.
 * Posts one hidden field, `name`, with the place codes comma separated (the API reads
 * mos.core.places codes). A place inside another chosen one is refused here and by the API.
 */
export function PlacePicker({
  name,
  legend,
  defaultValues = ["IN"],
  hint,
  kinds = ["country", "region", "city"],
}: {
  name: string;
  legend: string;
  defaultValues?: readonly string[];
  hint?: string;
  /** Which kinds of place may be added (a market's places are inside its country). */
  kinds?: readonly ("country" | "region" | "city")[];
}) {
  const id = useId();
  const nameOf = (c: string) => countryName(c, "en-IN");
  const [codes, setCodes] = useState<string[]>(() => [...new Set(defaultValues.filter(Boolean))]);
  const [kind, setKind] = useState<"country" | "region" | "city">(kinds.includes("region") ? "region" : (kinds[0] ?? "country"));
  const [country, setCountry] = useState("IN");
  const [region, setRegion] = useState("IN-MH");
  const [city, setCity] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  // Said to a screen reader after a place is added or removed.
  const [said, setSaid] = useState("");
  const chips = useRef<HTMLUListElement>(null);
  const kindSelect = useRef<HTMLSelectElement>(null);
  const countries = useMemo(
    () => placeCountries().map((c) => [c, countryName(c, "en-IN")] as const).sort((a, b) => a[1].localeCompare(b[1])),
    [],
  );
  const regions = useMemo(() => indiaRegions(), []);
  // A form that resets after saving (ActionForm's resetOnSuccess) starts this over too.
  const box = useRef<HTMLFieldSetElement>(null);
  const first = useRef(defaultValues);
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
    // What was picked comes back after the page reloaded (ActionForm, lib/form-resume.ts).
    const input = hidden.current;
    const restore = (event: Event) => {
      const value = (event as CustomEvent<string[]>).detail?.[0] ?? "";
      setCodes([...new Set(value.split(",").map((c) => c.trim()).filter(Boolean))]);
    };
    input?.addEventListener(RESTORE_EVENT, restore);
    return () => {
      form.removeEventListener("reset", reset);
      input?.removeEventListener(RESTORE_EVENT, restore);
    };
  }, []);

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
        <Button type="button" variant="secondary" onClick={add}>
          <Plus aria-hidden="true" className="size-4" />
          Add place
        </Button>
      </div>
      {problem ? (
        <p role="alert" className="text-[0.8125rem] text-danger">
          {problem}
        </p>
      ) : hint ? (
        <p className="text-[0.75rem] text-fg-muted">{hint}</p>
      ) : null}
    </fieldset>
  );
}
