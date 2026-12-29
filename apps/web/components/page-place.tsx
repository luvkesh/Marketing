"use client";

import { parsePlace, readPlace, writePlace } from "@mos/ui";
import { usePathname } from "next/navigation";
import { useEffect } from "react";

import { OWN_KEYS, hasPlace, keepable, putChoiceBack, soleGroup } from "@/lib/page-place";

/** How long after a page shows its kept choices are still looked for (parts that show late). */
const LOOK_MS = [0, 150, 600, 1500];

/**
 * Keeps a form's choices (a radio button, a list to pick from) in the page's address after `#`
 * and puts them back after a Refresh (lib/page-place.ts). One for the whole app, in the root
 * layout: it listens to the page's changes rather than wrapping every choice.
 */
export function PagePlace() {
  const path = usePathname();

  // A person's choice: into the address. A form put back to its start forgets its choices.
  useEffect(() => {
    const changed = (event: Event) => {
      const field = event.target;
      if (!keepable(field)) return;
      if (field.tagName === "INPUT" && !field.checked) return;
      if (!soleGroup(document, field.name)) return;
      writePlace(field.name, field.value);
    };
    const reset = (event: Event) => {
      const form = event.target;
      if (!(form instanceof HTMLFormElement)) return;
      for (const el of [...form.elements]) if (keepable(el)) writePlace(el.name, null);
    };
    document.addEventListener("change", changed, true);
    document.addEventListener("reset", reset, true);
    return () => {
      document.removeEventListener("change", changed, true);
      document.removeEventListener("reset", reset, true);
    };
  }, []);

  // A page shows (the first, or one reached inside the app): put its kept choices back, and
  // bring the item an anchor names into view, which the browser does not do when `#` also
  // holds a place.
  useEffect(() => {
    const waiting = new Map(
      [...readPlace().values].filter(([key]) => !OWN_KEYS.has(key)),
    );
    const anchor = parsePlace(window.location.hash).anchor;
    let scrolled = !anchor || !hasPlace(window.location.hash);
    const timers = LOOK_MS.map((ms) =>
      window.setTimeout(() => {
        for (const [name, value] of waiting) {
          const group = soleGroup(document, name);
          if (group && group.every((f) => keepable(f)) && putChoiceBack(group, value)) waiting.delete(name);
        }
        if (!scrolled) {
          const item = document.getElementById(anchor);
          if (item) {
            item.scrollIntoView({ block: "start" });
            scrolled = true;
          }
        }
      }, ms),
    );
    return () => timers.forEach((t) => window.clearTimeout(t));
  }, [path]);

  return null;
}
