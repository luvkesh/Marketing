/**
 * Bringing a part of the page into view when the person would otherwise not see it: on a phone
 * the Ask chat, for one, starts under the page header, more than half a screen down.
 */

/** True when something whose top is `top` px from the top of a `height` px screen starts in its lower half or below. */
export function belowTheFold(top: number, height: number): boolean {
  return height > 0 && top > height / 2;
}

/**
 * Scrolls `element` to the top of the screen (under the top bar, by the page's scroll padding)
 * when it starts below the middle of the screen; leaves the page alone otherwise.
 */
export function landOn(element: Element | null): void {
  if (!element) return;
  if (!belowTheFold(element.getBoundingClientRect().top, window.innerHeight)) return;
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  element.scrollIntoView({
    block: "start",
    behavior: still ? "auto" : "smooth",
  });
}

/**
 * A link that lands on `id` when it leads to a filtered page (it has a query), so a phone
 * shows the results rather than the top of the page again; a link with no query (everything
 * cleared) opens at the top. Works for a GET form's action too: the browser keeps the
 * action's fragment when it adds the fields.
 */
export function landingHref(href: string, id: string): string {
  const bare = href.split("#")[0] ?? href;
  return bare.includes("?") ? `${bare}#${id}` : bare;
}
