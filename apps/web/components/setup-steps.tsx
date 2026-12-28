"use client";

import { useEffect, useState } from "react";

/**
 * A "Done" tag for one step of a form, shown once `when` (a CSS selector) matches inside the
 * element with id `root`, such as the input the voice recorder adds when a recording is kept.
 * It follows what the person did without a reload. Nothing is saved here.
 */
export function StepTick({ root, when }: { root: string; when: string }) {
  const [done, setDone] = useState(false);
  useEffect(() => {
    const el = document.getElementById(root);
    if (!el) return;
    const read = () => setDone(el.querySelector(when) !== null);
    read();
    const watch = new MutationObserver(read);
    watch.observe(el, { childList: true, subtree: true });
    el.addEventListener("input", read);
    el.addEventListener("change", read);
    return () => {
      watch.disconnect();
      el.removeEventListener("input", read);
      el.removeEventListener("change", read);
    };
  }, [root, when]);
  return done ? (
    <span className="mos-tag" data-tone="good">
      ✓ Done
    </span>
  ) : null;
}
