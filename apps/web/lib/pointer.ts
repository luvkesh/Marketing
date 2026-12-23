import { useSyncExternalStore } from "react";

const COARSE = "(pointer: coarse)";

/**
 * True on a touch-first screen (a tablet or phone; an iPad keeps it with a trackpad attached),
 * where nothing can rely on hover and a finger needs room. The server renders for a mouse,
 * and the browser corrects it as soon as the page runs.
 */
export function useCoarsePointer(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const query = window.matchMedia(COARSE);
      query.addEventListener("change", changed);
      return () => query.removeEventListener("change", changed);
    },
    () => window.matchMedia(COARSE).matches,
    () => false,
  );
}
