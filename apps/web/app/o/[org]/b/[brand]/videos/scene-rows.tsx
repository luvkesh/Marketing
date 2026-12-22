"use client";

import { Button } from "@mos/ui";
import { type ReactNode, useState } from "react";

/**
 * Scene rows, one shown to start with (or as many as the plan has): "Add a scene" shows
 * the next one. A removed row stays in the form with `scene{n}_skip` set, so its fields
 * are left out of the plan.
 */
export function SceneRows({
  rows,
  shown,
}: {
  rows: ReactNode[];
  shown: number;
}) {
  const [count, setCount] = useState(Math.max(1, Math.min(shown, rows.length)));
  return (
    <div className="flex flex-col gap-4">
      {rows.map((row, i) => (
        <div key={i} hidden={i >= count}>
          {i >= count ? (
            <input type="hidden" name={`scene${i + 1}_skip`} value="on" />
          ) : null}
          {row}
        </div>
      ))}
      <div className="flex flex-wrap gap-3">
        {count < rows.length ? (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => setCount(count + 1)}
          >
            Add a scene
          </Button>
        ) : null}
        {count > 1 ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setCount(count - 1)}
          >
            Remove the last scene
          </Button>
        ) : null}
      </div>
    </div>
  );
}
