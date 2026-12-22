"use client";

import { ChipChoice } from "@mos/ui";
import { useState } from "react";

/**
 * Chips with a limit: once `max` are ticked the others are off until one is unticked, and
 * the legend counts them ("3 of 5 picked"), so the form cannot be sent with too many.
 */
export function LimitedChipChoice({
  name,
  legend,
  options,
  defaultValue,
  max,
}: {
  name: string;
  legend: string;
  options: readonly { value: string; label: string; emoji?: string }[];
  defaultValue: readonly string[];
  max: number;
}) {
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set(defaultValue));
  return (
    <div
      onChange={(event) => {
        const box = event.target as HTMLInputElement;
        if (box.name !== name) return;
        setPicked((before) => {
          const next = new Set(before);
          if (box.checked) next.add(box.value);
          else next.delete(box.value);
          return next;
        });
      }}
    >
      <ChipChoice
        name={name}
        legend={`${legend} (${picked.size} of ${max} picked)`}
        defaultValue={defaultValue}
        options={options.map((o) => ({ ...o, disabled: !picked.has(o.value) && picked.size >= max }))}
      />
    </div>
  );
}
