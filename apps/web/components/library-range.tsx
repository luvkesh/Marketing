"use client";

import { type CSSProperties, useState } from "react";

/** The /css-lib example of `mos-range`: its green fill follows the knob, as in the app. */
export function LibraryRange({ id, defaultValue = 40 }: { id: string; defaultValue?: number }) {
  const [value, setValue] = useState(defaultValue);
  return (
    <input
      id={id}
      type="range"
      min={0}
      max={100}
      value={value}
      onChange={(event) => setValue(Number(event.target.value))}
      className="mos-range max-w-sm"
      style={{ "--at": value / 100 } as CSSProperties}
    />
  );
}
