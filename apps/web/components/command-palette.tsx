"use client";

import { Badge, cn, Kbd } from "@mos/ui";
import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, useSyncExternalStore } from "react";

import type { NavItem } from "@/lib/nav";
import { announceOpen, closeWhenOtherOpens } from "@/lib/overlays";
import {
  MIN_QUERY,
  matchCount,
  matchPages,
  shortcutLabel,
  step,
  type PaletteLabels,
  type PaletteResult,
} from "@/lib/palette";

const noSubscription = () => () => {};

interface Option {
  key: string;
  label: string;
  detail: string | null;
  tag: string;
  href: string;
}

/**
 * ⌘K / Ctrl K, or the Search button: go to a page, or find a product, objective,
 * document or other record of this brand by name. A modal native <dialog> with the
 * combobox pattern (WAI-ARIA APG): arrow keys move, Enter opens, Escape closes.
 */
export function CommandPalette({
  base,
  items,
  label = "Search…",
  labels,
}: {
  base: string;
  items: readonly NavItem[];
  /** The button's words, in the person's language. */
  label?: string;
  /** Everything else it says, in the person's language. */
  labels: PaletteLabels;
}) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const [query, setQuery] = useState("");
  const [records, setRecords] = useState<PaletteResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [failed, setFailed] = useState(false);
  const [active, setActive] = useState(-1);
  const shortcut = useSyncExternalStore(
    noSubscription,
    () => shortcutLabel(navigator.platform),
    () => "Ctrl K",
  );
  const pending = useRef<{ timer: number; controller: AbortController } | null>(null);

  const cancel = () => {
    if (pending.current) {
      window.clearTimeout(pending.current.timer);
      pending.current.controller.abort();
      pending.current = null;
    }
  };

  /** Records matching what was typed, asked for once typing pauses. */
  const lookUp = (text: string) => {
    cancel();
    const q = text.trim();
    setFailed(false);
    if (q.length < MIN_QUERY) {
      setRecords([]);
      setSearching(false);
      return;
    }
    setSearching(true);
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(`${base}/palette?${new URLSearchParams({ q }).toString()}`, {
          signal: controller.signal,
          cache: "no-store",
        });
        const body = (await response.json()) as { results: PaletteResult[] };
        setRecords(body.results);
        setFailed(!response.ok);
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      } finally {
        if (!controller.signal.aborted) setSearching(false);
      }
    }, 150);
    pending.current = { timer, controller };
  };

  const open = () => {
    cancel();
    setQuery("");
    setRecords([]);
    setSearching(false);
    setFailed(false);
    setActive(-1);
    announceOpen("palette");
    dialog.current?.showModal();
    input.current?.focus();
  };

  const openRef = useRef(open);
  useEffect(() => {
    openRef.current = open;
  });
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (!dialog.current?.open) openRef.current();
      }
    };
    window.addEventListener("keydown", onKey);
    const stop = closeWhenOtherOpens("palette", () => dialog.current?.close());
    return () => {
      window.removeEventListener("keydown", onKey);
      stop();
      cancel();
    };
  }, []);

  // Every matching page: the list scrolls, and the highlighted one is kept in view.
  const pages: Option[] = matchPages(items, query).map((item) => ({
    key: `page:${item.segment}`,
    label: item.label,
    detail: null,
    tag: labels.page,
    href: `${base}/${item.segment}`,
  }));
  const found: Option[] = records.map((r) => ({
    key: `${r.kind}:${r.id}`,
    label: r.title,
    detail: r.detail,
    tag: labels.kinds[r.kind],
    href: r.href,
  }));
  const options = [...pages, ...found];

  // Arrow keys can reach an option below the fold of the scrolling list.
  useEffect(() => {
    if (active >= 0) document.getElementById(`${listId}-${active}`)?.scrollIntoView?.({ block: "nearest" });
  }, [active, listId]);

  const choose = (option: Option | undefined) => {
    if (!option) return;
    dialog.current?.close();
    router.push(option.href);
  };

  const renderOption = (option: Option, index: number) => (
    <li
      key={option.key}
      id={`${listId}-${index}`}
      role="option"
      aria-selected={index === active}
      data-active={index === active ? "" : undefined}
      className={cn(
        "mos-option flex cursor-pointer items-center justify-between gap-3 rounded-xl px-3 py-2 text-sm",
        index === active ? undefined : "hover:bg-fg/5",
      )}
      onMouseDown={(event) => event.preventDefault()}
      onClick={() => choose(option)}
    >
      <span className="min-w-0">
        <span className="block truncate font-medium">{option.label}</span>
        {option.detail ? <span className="block truncate text-[0.75rem] text-fg-muted">{option.detail}</span> : null}
      </span>
      <Badge>{option.tag}</Badge>
    </li>
  );

  const q = query.trim();
  return (
    <>
      <button
        type="button"
        onClick={open}
        aria-keyshortcuts="Control+K Meta+K"
        className="flex h-9 w-full items-center gap-2 rounded-full border border-transparent bg-fg/[0.06] px-3.5 text-sm max-sm:size-10 max-sm:justify-center max-sm:px-0 text-fg-muted transition-[color,border-color] duration-150 ease-soft hover:border-fg-muted/40 hover:text-fg"
      >
        <Search aria-hidden="true" className="size-4 shrink-0" />
        {/* A phone's bar has room for the magnifier only; the words stay as the button's name
            (sr-only), so the name is the words on screen and needs no aria-label. */}
        <span className="min-w-0 flex-1 truncate text-left max-sm:sr-only">{label}</span>
        {/* Phones have no keyboard shortcut, and the top bar has no room for one. The key is
            said by aria-keyshortcuts, not read out as part of the name. */}
        <Kbd aria-hidden="true" className="hidden sm:inline-flex pointer-coarse:hidden!">
          {shortcut}
        </Kbd>
      </button>
      <dialog
        ref={dialog}
        aria-label={labels.dialog}
        className="mx-auto mt-[12vh] max-h-[calc(100dvh-12vh-1rem)] w-[calc(100%-2rem)] max-w-xl overflow-hidden open:flex open:flex-col mos-liquid rounded-[22px] p-0 text-fg backdrop:bg-black/30 backdrop:backdrop-blur-sm open:animate-in open:fade-in-0 open:zoom-in-95 open:duration-150"
        onClick={(event) => {
          if (event.target === dialog.current) dialog.current.close();
        }}
      >
        {/* On a short screen (400% zoom) the list shrinks and scrolls; the box and the live
            count under it always stay in view. */}
        <div className="shrink-0 border-b border-border p-3">
          <label htmlFor={`${listId}-input`} className="sr-only">
            {labels.input}
          </label>
          <input
            ref={input}
            id={`${listId}-input`}
            role="combobox"
            aria-expanded={options.length > 0}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
            autoComplete="off"
            placeholder={labels.placeholder}
            className="w-full bg-transparent text-[1rem] outline-none sm:pointer-fine:text-sm"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(-1);
              lookUp(event.target.value);
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                setActive((current) => step(current, options.length, event.key === "ArrowDown" ? 1 : -1));
              } else if (event.key === "Enter") {
                event.preventDefault();
                choose(options[active >= 0 ? active : 0]);
              }
            }}
          />
        </div>
        <ul id={listId} role="listbox" aria-label={labels.results} className="max-h-[50vh] min-h-0 overflow-y-auto p-2">
          {pages.map((option, index) => renderOption(option, index))}
          {found.map((option, index) => renderOption(option, pages.length + index))}
        </ul>
        <p className="shrink-0 border-t border-border px-4 py-2 text-[0.75rem] text-fg-muted" aria-live="polite">
          {q.length > 0 && q.length < MIN_QUERY
            ? labels.min
            : searching
              ? labels.searching
              : failed
                ? labels.failed
                : q.length >= MIN_QUERY
                  ? matchCount(labels, records.length, q, pages.length)
                  : labels.idle}
        </p>
      </dialog>
    </>
  );
}
