"use client";

import { useEffect, useState } from "react";

import { placeValue, writePlace } from "./place";

/** The address key for the open side panel or pop-up (one at a time, as they are modal). */
export const SHEET_KEY = "sheet";

/**
 * Open state for a Sheet or Dialog named `place`, kept in the address as `#sheet=<place>`.
 * Without `place`, or when the page holds `open` itself, nothing changes. Opened once the page
 * is in the browser, because the server never sees `#`.
 */
export function usePlacedOpen(
  place: string | undefined,
  { open, defaultOpen, onOpenChange }: { open?: boolean; defaultOpen?: boolean; onOpenChange?: (open: boolean) => void },
): { open?: boolean; onOpenChange?: (open: boolean) => void } {
  const kept = place !== undefined && open === undefined;
  const [own, setOwn] = useState(defaultOpen ?? false);
  useEffect(() => {
    if (kept && placeValue(SHEET_KEY) === place) setOwn(true);
  }, [kept, place]);
  if (!kept) return {};
  return {
    open: own,
    onOpenChange: (next: boolean) => {
      setOwn(next);
      if (next) writePlace(SHEET_KEY, place);
      else if (placeValue(SHEET_KEY) === place) writePlace(SHEET_KEY, null);
      onOpenChange?.(next);
    },
  };
}
