"use client";

import { ImageOff, Plus, X } from "lucide-react";
import { type CSSProperties, type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";

import { cn } from "./cn";

/**
 * Free-text chips: each value is a chip with a remove button, posted as a hidden input under
 * `name` (read with `form.getAll(name)`). Suggestions not yet chosen show as dashed chips that
 * add themselves on click. Part of the setup kit (css/setup.css, shown on /css-lib).
 */
export function ChipInput({
  name,
  legend,
  defaultValues = [],
  suggestions = [],
  addLabel = "Add your own",
  placeholder = "Type and press Enter",
  maxLength = 100,
  max = 20,
  className,
}: {
  name: string;
  legend: string;
  defaultValues?: readonly string[];
  suggestions?: readonly string[];
  addLabel?: string;
  placeholder?: string;
  maxLength?: number;
  max?: number;
  className?: string;
}) {
  const id = useId();
  const [values, setValues] = useState<string[]>(() => [...new Set(defaultValues.filter(Boolean))]);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");
  // What a screen reader hears after a chip is added or removed, and where focus goes next:
  // the pressed button goes away with its chip, which would drop focus to the page.
  const [said, setSaid] = useState("");
  const list = useRef<HTMLUListElement>(null);
  const focusNext = useRef<string | null>(null);
  useEffect(() => {
    const sel = focusNext.current;
    if (!sel || !list.current) return;
    focusNext.current = null;
    const target = list.current.querySelector<HTMLElement>(sel) ?? list.current.querySelector<HTMLElement>("[data-chip-add]");
    target?.focus();
  });
  const has = (v: string) => values.some((x) => x.toLowerCase() === v.toLowerCase());
  const add = (raw: string) => {
    const v = raw.trim().slice(0, maxLength);
    if (v && !has(v) && values.length < max) {
      setValues((l) => [...l, v]);
      setSaid(`${v} added`);
    }
  };
  const remove = (v: string) => {
    const at = values.indexOf(v);
    const rest = values.filter((x) => x !== v);
    setValues(rest);
    setSaid(`${v} removed`);
    // The next chip's remove button, else the one before, else "Add your own".
    focusNext.current = rest.length ? `[data-chip-remove="${Math.min(at, rest.length - 1)}"]` : "[data-chip-add]";
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      add(draft);
      setDraft("");
    } else if (e.key === "Escape") {
      setAdding(false);
      setDraft("");
      focusNext.current = "[data-chip-add]";
    }
  };
  return (
    <fieldset className={cn("min-w-0", className)}>
      <legend id={`${id}-legend`} className="mb-2 text-[0.8125rem] font-medium text-fg">
        {legend}
      </legend>
      <ul ref={list} className="mos-chips" aria-labelledby={`${id}-legend`}>
        {values.map((v, i) => (
          <li key={v} className="mos-chip" data-on="">
            <input type="hidden" name={name} value={v} />
            {v}
            <button type="button" className="mos-chip-remove" data-chip-remove={i} aria-label={`Remove ${v}`} onClick={() => remove(v)}>
              <X aria-hidden="true" className="size-3.5" />
            </button>
          </li>
        ))}
        {suggestions
          .filter((s) => !has(s))
          .map((s, i) => (
            <li key={`s-${s}`}>
              <button
                type="button"
                className="mos-chip"
                data-add=""
                data-chip-suggestion={i}
                onClick={() => {
                  add(s);
                  // This suggestion becomes a chip: go on to the next one.
                  focusNext.current = `[data-chip-suggestion="${i}"]`;
                }}
              >
                <Plus aria-hidden="true" className="size-3.5" />
                <span className="sr-only">Add </span>
                {s}
              </button>
            </li>
          ))}
        <li>
          {adding ? (
            <span className="mos-chip" data-on="">
              <input
                type="text"
                dir="auto"
                autoFocus
                aria-label={`${legend}: ${addLabel}`}
                value={draft}
                maxLength={maxLength}
                placeholder={placeholder}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={onKey}
                onBlur={() => {
                  add(draft);
                  setDraft("");
                  setAdding(false);
                }}
              />
            </span>
          ) : (
            <button type="button" className="mos-chip" data-add="" data-chip-add="" onClick={() => setAdding(true)}>
              <Plus aria-hidden="true" className="size-3.5" />
              {addLabel}
            </button>
          )}
        </li>
      </ul>
      <p className="sr-only" aria-live="polite">
        {said}
      </p>
    </fieldset>
  );
}

/**
 * A slider over a few named stops (e.g. monthly marketing spend), with the chosen stop shown
 * in a bubble. It posts the stop's `value`. Part of the setup kit.
 */
export function RangeChoice({
  name,
  label,
  stops,
  defaultIndex = 0,
  className,
}: {
  name: string;
  label: string;
  stops: readonly { value: string; label: string }[];
  defaultIndex?: number;
  className?: string;
}) {
  const id = useId();
  const [at, setAt] = useState(Math.min(Math.max(defaultIndex, 0), stops.length - 1));
  const fill = stops.length > 1 ? (at / (stops.length - 1)) * 100 : 0;
  const stop = stops[at];
  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <label htmlFor={id} className="text-[0.8125rem] font-medium text-fg">
        {label}
      </label>
      <div className="relative pt-9">
        <span
          className="mos-stops-value absolute top-0"
          style={{ left: `${fill}%`, transform: `translateX(-${fill}%)` }}
          aria-hidden="true"
        >
          {stop?.label}
        </span>
        <input
          id={id}
          type="range"
          className="mos-stops"
          min={0}
          max={stops.length - 1}
          step={1}
          value={at}
          aria-valuetext={stop?.label}
          onChange={(e) => setAt(Number(e.target.value))}
          style={{ "--at": fill / 100 } as CSSProperties}
        />
        <input type="hidden" name={name} value={stop?.value ?? ""} />
      </div>
      <div className="flex justify-between text-[0.75rem] text-fg-muted" aria-hidden="true">
        <span>{stops[0]?.label}</span>
        <span>{stops[stops.length - 1]?.label}</span>
      </div>
    </div>
  );
}

/**
 * A picture from another site (the business's own website, read by the setup scan). If the
 * browser cannot load it (the site blocks other pages from showing it, or it has moved), a calm
 * `mos-picture-missing` tile takes its place instead of the browser's broken-image frame.
 * No referrer is sent, so sites that refuse pictures shown on other pages still serve them.
 */
export function SitePicture({
  src,
  alt,
  className,
  missingClassName,
  missingLabel = "Can't show this one",
}: {
  src: string;
  alt: string;
  /** Classes for the picture itself. */
  className?: string;
  /** Classes for the stand-in tile, e.g. to fill a photo tile's square. */
  missingClassName?: string;
  missingLabel?: string;
}) {
  const ref = useRef<HTMLImageElement>(null);
  const [missing, setMissing] = useState(false);
  // A picture that failed before the page came alive never fires onError again: check it once.
  useEffect(() => {
    const img = ref.current;
    if (img && img.complete && img.naturalWidth === 0) setMissing(true);
  }, []);
  if (missing) {
    return (
      <span className={cn("mos-picture-missing", missingClassName)} role="img" aria-label={`${alt} (could not be shown)`}>
        <ImageOff aria-hidden="true" className="size-4" />
        <span>{missingLabel}</span>
      </span>
    );
  }
  return (
    <img
      ref={ref}
      src={src}
      alt={alt}
      className={className}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setMissing(true)}
    />
  );
}

// A picture narrower than this is a placeholder, not a logo.
const MIN_LOGO_PX = 16;

/**
 * A company's own logo, read from its website (`logoSourcesOf` in the web app lists where), on
 * a small white tile: competitors and the AI team's ideas in setup. Tries each address
 * in `sources` in turn and shows `fallback` once none can be loaded (the site has none, blocks
 * other pages from showing it, or answers with something that is not a picture). Decorative:
 * the company's name always stands beside it. No referrer is sent.
 */
export function SiteLogo({ sources, fallback }: { sources: readonly string[]; fallback: ReactNode }) {
  const ref = useRef<HTMLImageElement>(null);
  const [at, setAt] = useState(0);
  const src = sources[at];
  const next = () => setAt((n) => n + 1);
  // A picture that loaded or failed before the page came alive fires no event again: check it once.
  useEffect(() => {
    const img = ref.current;
    if (img && img.complete && img.naturalWidth < MIN_LOGO_PX) next();
  }, [src]);
  if (!src) return <>{fallback}</>;
  return (
    <span className="mos-site-logo" aria-hidden="true">
      <img
        key={src}
        ref={ref}
        src={src}
        alt=""
        loading="lazy"
        referrerPolicy="no-referrer"
        onError={next}
        // Some sites answer with a one-pixel placeholder: too small to be a logo.
        onLoad={(e) => {
          if (e.currentTarget.naturalWidth < MIN_LOGO_PX) next();
        }}
      />
    </span>
  );
}
