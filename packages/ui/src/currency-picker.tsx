"use client";

import { Check, ChevronRight, Search } from "lucide-react";
import { type KeyboardEvent, useEffect, useId, useMemo, useRef, useState } from "react";

import { cn } from "./cn";
import { type Currency, CURRENCY_LIST, currencyInfo, POPULAR_CURRENCIES, searchCurrencies } from "./currencies";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "./sheet";

/** The panel's words, for a page in another language; `{n}` and `{q}` are filled in. */
export interface CurrencyPickerLabels {
  hint: string;
  search: string;
  searchPlaceholder: string;
  list: string;
  close: string;
  leaveEmpty: string;
  foundOne: string;
  foundMany: string;
  none: string;
}

const ENGLISH: CurrencyPickerLabels = {
  hint: "Type a sign, a code or a name: ₹, AED or dirham.",
  search: "Search currencies",
  searchPlaceholder: "₹, INR or rupee",
  list: "Currencies",
  close: "Close",
  leaveEmpty: "Leave it empty",
  foundOne: "1 currency found",
  foundMany: "{n} currencies found",
  none: "No currency matches “{q}”. Try its code, such as USD, or its name.",
};

// Vowel signs are marks in Devanagari and other scripts: kept, only case is folded.
const fold = (text: string) => text.normalize("NFC").toLocaleLowerCase();

/**
 * The currencies that match `query`: by sign, code or English name (`searchCurrencies`),
 * then by the name the page shows (`names`, such as INR: "भारतीय रुपया"), so typing in the
 * page's language finds them too.
 */
export function findCurrencies(
  query: string,
  list: readonly Currency[],
  names?: Readonly<Record<string, string>>,
): Currency[] {
  const found = searchCurrencies(query, list);
  const q = fold(query.trim());
  if (!names || !q) return found;
  const seen = new Set(found.map((c) => c.code));
  return [...found, ...list.filter((c) => !seen.has(c.code) && fold(names[c.code] ?? "").includes(q))];
}

/**
 * Pick a currency on its own panel, by typing its sign, code or name (owner, 2026-12-22:
 * "this should rather be a page where user also has an option to type a currency - symbol,
 * code or full name"). The field shows the sign, the code and the name ("₹ INR · Indian
 * Rupee"); pressing it opens a side panel with a search box and every currency the API takes,
 * the ones used most first. Posts one hidden field, `name`, holding the code. `emptyLabel`
 * adds a "leave it empty" choice for a field that may be blank. A form reset puts the first
 * value back. Styles: css/currency.css (mos-currency-*), shown on /css-lib.
 */
export function CurrencyPicker({
  id,
  name,
  defaultValue = "",
  emptyLabel,
  title = "Pick a currency",
  placeholder = "Pick a currency",
  className,
  describedBy,
  labels,
  names,
}: {
  /** The field's id, for its Label's htmlFor. */
  id: string;
  name: string;
  defaultValue?: string;
  /** What an empty field means ("Not money", "The country's own"); offers the empty choice. */
  emptyLabel?: string;
  title?: string;
  placeholder?: string;
  className?: string;
  describedBy?: string;
  /** The panel's words in the page's language; English when left out. */
  labels?: Partial<CurrencyPickerLabels>;
  /**
   * Currency names in the page's language by code (Intl.DisplayNames); a code it lacks keeps
   * its English name, and search still finds the English names.
   */
  names?: Readonly<Record<string, string>>;
}) {
  const words = { ...ENGLISH, ...labels };
  const named = (c: Currency) => names?.[c.code] ?? c.name;
  const auto = useId();
  const listId = `${auto}-list`;
  const first = useRef(defaultValue.trim().toUpperCase());
  const [value, setValue] = useState(first.current);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const hidden = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const field = useRef<HTMLButtonElement>(null);

  // A form that resets after saving (ActionForm's resetOnSuccess) starts this over too.
  useEffect(() => {
    const form = hidden.current?.form;
    if (!form) return;
    const reset = () => setValue(first.current);
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, []);

  // A code saved earlier that the list does not hold stays offered.
  const all = useMemo<readonly Currency[]>(
    () => (value && !CURRENCY_LIST.some((c) => c.code === value) ? [currencyInfo(value), ...CURRENCY_LIST] : CURRENCY_LIST),
    [value],
  );
  const found = useMemo(() => findCurrencies(query, all, names), [query, all, names]);
  const choices: (Currency | null)[] = emptyLabel && !query.trim() ? [null, ...found] : found;
  const popularCount = query.trim() ? 0 : POPULAR_CURRENCIES.length + (emptyLabel ? 1 : 0);

  useEffect(() => setActive(0), [query]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const pick = (code: string) => {
    setValue(code);
    setOpen(false);
    // Let a form that watches its fields (onChange) see the new value.
    queueMicrotask(() => hidden.current?.dispatchEvent(new Event("change", { bubbles: true })));
  };
  const onOpen = (next: boolean) => {
    setOpen(next);
    if (next) {
      setQuery("");
      const at = choices.findIndex((c) => (c?.code ?? "") === value);
      setActive(Math.max(0, at));
    }
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(choices.length - 1, i + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(0, i - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const c = choices[active];
      if (c !== undefined) pick(c?.code ?? "");
    }
  };

  const shown = value ? currencyInfo(value) : null;
  const optionId = (i: number) => `${auto}-o${i}`;
  return (
    <>
      <input ref={hidden} type="hidden" name={name} value={value} />
      <button
        ref={field}
        type="button"
        id={id}
        className={cn("mos-currency-field", className)}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-describedby={describedBy}
        data-empty={shown ? undefined : ""}
        onClick={() => onOpen(true)}
      >
        {shown ? (
          <>
            <span className="mos-currency-sign" aria-hidden="true">
              {shown.symbol || shown.code}
            </span>
            <span className="mos-currency-code">{shown.code}</span>
            {shown.name !== shown.code ? <span className="mos-currency-name">{named(shown)}</span> : null}
          </>
        ) : (
          <span className="mos-currency-name">{emptyLabel ?? placeholder}</span>
        )}
        <ChevronRight aria-hidden="true" className="mos-currency-chevron" />
      </button>
      <Sheet open={open} onOpenChange={onOpen}>
        <SheetContent
          className="mos-currency-panel"
          closeLabel={words.close}
          // The field opens the panel from outside the Sheet, so Radix has no trigger to give
          // focus back to: without this it fell to the page body.
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            field.current?.focus();
          }}
        >
          <SheetHeader>
            <SheetTitle>{title}</SheetTitle>
            <SheetDescription>{words.hint}</SheetDescription>
          </SheetHeader>
          <div className="mos-currency-search">
            <Search aria-hidden="true" className="size-4 shrink-0 text-fg-muted" />
            <input
              type="search"
              role="combobox"
              aria-label={words.search}
              aria-expanded="true"
              aria-controls={listId}
              aria-autocomplete="list"
              aria-activedescendant={choices.length ? optionId(active) : undefined}
              placeholder={words.searchPlaceholder}
              autoComplete="off"
              spellCheck={false}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={onKey}
            />
          </div>
          <p className="sr-only" aria-live="polite">
            {query.trim() ? (found.length === 1 ? words.foundOne : words.foundMany.replace("{n}", String(found.length))) : ""}
          </p>
          {choices.length ? (
            // Not a Tab stop: the keys work from the search box (aria-activedescendant).
            <ul ref={list} id={listId} role="listbox" aria-label={words.list} tabIndex={-1} className="mos-currency-list">
              {choices.map((c, i) => {
                const code = c?.code ?? "";
                const selected = code === value;
                return (
                  <li
                    key={code || "empty"}
                    id={optionId(i)}
                    role="option"
                    aria-selected={selected}
                    data-index={i}
                    data-active={i === active ? "" : undefined}
                    data-divider={popularCount && i === popularCount ? "" : undefined}
                    className="mos-option mos-currency-option"
                    onClick={() => pick(code)}
                    onMouseMove={() => setActive(i)}
                  >
                    <span className="mos-currency-sign" aria-hidden="true">
                      {c ? c.symbol || c.code : "–"}
                    </span>
                    <span className="mos-currency-text">
                      <span className="mos-currency-code">{c ? c.code : emptyLabel}</span>
                      <span className="mos-currency-name">{c ? named(c) : words.leaveEmpty}</span>
                    </span>
                    {selected ? <Check aria-hidden="true" className="size-4 shrink-0 text-accent" /> : null}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="mos-currency-none" role="status">
              {words.none.replace("{q}", query.trim())}
            </p>
          )}
        </SheetContent>
      </Sheet>
    </>
  );
}
