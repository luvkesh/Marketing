"use client";

import { useEffect } from "react";

/**
 * Moves focus to the element `id` when the page was opened at `#id` (a form that redirects
 * to its own result, for one), so a screen reader reads the result and Tab goes on from
 * there instead of from the top of the page. The element needs `tabIndex={-1}`. `token`
 * says which result it is: a new one (another calculation) is focused again.
 */
export function FocusOnArrival({ id, token }: { id: string; token: string }) {
  useEffect(() => {
    if (window.location.hash !== `#${id}`) return;
    const target = document.getElementById(id);
    if (!target || target.contains(document.activeElement)) return;
    target.focus({ preventScroll: false });
  }, [id, token]);
  return null;
}
