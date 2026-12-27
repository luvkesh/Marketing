import { useRef } from "react";

/**
 * Where focus goes when a dialog or sheet closes: back to what had focus when it opened.
 * Radix returns focus only to its own Trigger; a pop-up opened from a link, a menu item or a
 * plain button dropped focus to the page. A handler that prevents the default keeps its own
 * choice (the Ask drawer, the currency picker).
 */
export function useOpener() {
  const opener = useRef<HTMLElement | null>(null);
  return {
    remember() {
      const active = document.activeElement;
      opener.current = active instanceof HTMLElement && active !== document.body ? active : null;
    },
    restore(event: Event, own?: (event: Event) => void) {
      own?.(event);
      if (event.defaultPrevented) return;
      const target = opener.current;
      opener.current = null;
      if (target?.isConnected) {
        event.preventDefault();
        target.focus();
      }
    },
  };
}
