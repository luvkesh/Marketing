"use client";

import { type ReactNode, useState } from "react";

/**
 * Holds a chip list to at most `max` ticks: a tick past it is undone at once, with a note,
 * instead of an error only after Save. The chips stay plain form inputs.
 */
export function ChipLimit({ name, max, children }: { name: string; max: number; children: ReactNode }) {
  const [full, setFull] = useState(false);
  return (
    <div
      onChange={(e) => {
        const box = e.target as HTMLInputElement;
        if (box.type !== "checkbox" || box.name !== name) return;
        const ticked = e.currentTarget.querySelectorAll(`input[type="checkbox"][name="${CSS.escape(name)}"]:checked`).length;
        if (box.checked && ticked > max) {
          box.checked = false;
          setFull(true);
        } else {
          setFull(false);
        }
      }}
    >
      {children}
      {full ? (
        <p role="status" className="mt-2 text-[0.8125rem] text-fg-muted">
          Up to {max}. Untick one to pick another.
        </p>
      ) : null}
    </div>
  );
}
