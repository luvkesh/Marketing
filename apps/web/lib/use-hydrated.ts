import { useSyncExternalStore } from "react";

/** Nothing ever changes after hydration, so there is nothing to listen to. */
function subscribe(): () => void {
  return () => undefined;
}

/**
 * False in the server HTML and while React hydrates it, true once the page's scripts run
 * (and straight away for a part mounted later, after a client-side navigation).
 *
 * For forms that work only through their script (they upload a file from the page, or call
 * an action with what the script gathered): until hydration their `onSubmit` does not exist,
 * and an early press makes the browser send the form by itself as a plain GET, which reloads
 * the page and loses what was typed. Their submit button stays disabled until this is true.
 * Forms a server action can take name their `action` instead (components/action-form.tsx).
 */
export function useHydrated(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => true,
    () => false,
  );
}
