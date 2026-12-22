import { useSyncExternalStore } from "react";

const never = () => () => {};

/**
 * Whether the page's scripts have taken over (React has hydrated it). Until then a form that
 * works only through those scripts (it sends a file from the page) cannot do its work: its
 * button waits, so an early press sends nothing and nothing typed is lost.
 */
export function usePageReady(): boolean {
  return useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
}

/** The submit button's label while the page gets ready. */
export const GETTING_READY = "Getting ready…";
