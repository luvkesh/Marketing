/**
 * Keeping a keyboard or screen-reader user's place when what they pressed goes away
 * (a removed item, a chip, a step that replaces itself). Browser-only helpers.
 */

let region: HTMLElement | null = null;

/** Says `text` politely through one shared live region (a screen reader reads it once). */
export function announce(text: string): void {
  if (typeof document === "undefined" || !text) return;
  if (!region || !region.isConnected) {
    region = document.createElement("div");
    region.setAttribute("role", "status");
    region.setAttribute("aria-live", "polite");
    region.className = "sr-only";
    region.dataset.announcer = "";
    document.body.append(region);
  }
  const target = region;
  // Cleared first, so the same words said twice are read twice.
  target.textContent = "";
  window.setTimeout(() => {
    target.textContent = text;
  }, 60);
}

/** Whether focus has fallen out of the page's controls (to the body, or a removed element). */
export function focusLost(): boolean {
  const active = document.activeElement;
  return !active || active === document.body || !active.isConnected;
}

/**
 * Remembers where to put focus if `from` is removed: the nearest heading of each section that
 * holds it, then the page's main area. Call `restore()` once the removal has happened (it
 * looks again for up to 15 s, as a server refresh can take a moment); it moves focus only when
 * focus was lost, so a person who moved on is left alone.
 */
export function keepPlace(from: Element | null, onLost?: () => void): { restore: () => void } {
  const places: HTMLElement[] = [];
  for (let el = from?.parentElement ?? null; el && el !== document.body; el = el.parentElement) {
    const heading = el.querySelector<HTMLElement>(":scope > h1, :scope > h2, :scope > h3, :scope > header h2, :scope > header h3");
    if (heading && !places.includes(heading)) places.push(heading);
    if (el.id === "main") places.push(el);
  }
  const main = document.getElementById("main");
  if (main) places.push(main);
  return {
    restore() {
      let tries = 0;
      const look = () => {
        if (focusLost()) {
          onLost?.();
          const place = places.find((p) => p.isConnected);
          if (place) {
            if (!place.hasAttribute("tabindex")) place.setAttribute("tabindex", "-1");
            place.focus({ preventScroll: false });
          }
          return;
        }
        // Focus moved on to something else that is still there: leave it.
        if (from && !from.contains(document.activeElement)) return;
        // A save and the page's refresh can take several seconds on a slow line.
        if (++tries < 150) window.setTimeout(look, 100);
      };
      look();
    },
  };
}

/** The scroll behaviour to use: none of the smooth movement for people who asked for less motion. */
export function scrollBehavior(): ScrollBehavior {
  if (typeof window === "undefined") return "auto";
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}
