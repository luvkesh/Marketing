"use client";

import { Button, Input } from "@mos/ui";
import { useEffect, useRef, useState } from "react";

import { MAX_PILLARS, type PillarRow } from "@/lib/strategy";

const EMPTY: PillarRow = { name: "", share: "", description: "" };

/**
 * The strategy's main themes as rows: a name, its share of posts and a description, with
 * "Add a theme" for the next one. Shares are optional; given, every theme has one and they
 * add up to 100 (the API checks it).
 */
export function PillarRows({ id, initial = [] }: { id: string; initial?: PillarRow[] }) {
  const start = () => (initial.length ? initial : [{ ...EMPTY }, { ...EMPTY }]);
  const [rows, setRows] = useState<PillarRow[]>(start);
  // Keys that stay with a row when one above it is removed.
  const [keys, setKeys] = useState<number[]>(() => rows.map((_, i) => i));
  const ref = useRef<HTMLFieldSetElement>(null);
  // A form cleared after saving clears the rows too.
  useEffect(() => {
    const form = ref.current?.form;
    if (!form) return;
    const reset = () => {
      const fresh = initial.length ? initial : [{ ...EMPTY }, { ...EMPTY }];
      setRows(fresh);
      setKeys(fresh.map((_, i) => i));
    };
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, [initial]);
  const set = (i: number, part: keyof PillarRow, value: string) =>
    setRows((all) => all.map((row, j) => (j === i ? { ...row, [part]: value } : row)));
  return (
    <fieldset ref={ref} className="flex flex-col gap-2">
      <legend className="mb-1 text-[0.8125rem] font-medium">Main themes</legend>
      <p className="text-[0.75rem] text-fg-muted">
        What the posts are about. A share of posts is optional; if you give one, give one to every theme, adding up to 100.
      </p>
      {rows.map((row, i) => (
        // Rows are not boxes inside the card (no box in a box): a divider sets each one apart.
        <div key={keys[i]} className="flex flex-col gap-1.5 border-t border-border/60 pt-2 first-of-type:border-t-0 first-of-type:pt-0">
          <div className="grid grid-cols-[minmax(0,1fr)_5.5rem] gap-2">
            <Input
              aria-label={`Theme ${i + 1} name`}
              id={i === 0 ? `${id}-pillar-name` : undefined}
              name="pillar_name"
              value={row.name}
              onChange={(e) => set(i, "name", e.target.value)}
              maxLength={100}
              placeholder={i === 0 ? "e.g. Destinations" : "Theme name"}
            />
            <Input
              aria-label={`Theme ${i + 1} share of posts in %`}
              name="pillar_share"
              value={row.share}
              onChange={(e) => set(i, "share", e.target.value)}
              inputMode="numeric"
              maxLength={4}
              placeholder="% posts"
            />
          </div>
          <Input
            aria-label={`Theme ${i + 1} description`}
            name="pillar_description"
            value={row.description}
            onChange={(e) => set(i, "description", e.target.value)}
            maxLength={1000}
            placeholder="Description (optional)"
          />
          {rows.length > 1 ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="self-start"
              onClick={() => {
                setRows((all) => all.filter((_, j) => j !== i));
                setKeys((all) => all.filter((_, j) => j !== i));
              }}
            >
              Remove theme {i + 1}
            </Button>
          ) : null}
        </div>
      ))}
      {rows.length < MAX_PILLARS ? (
        <Button
          type="button"
          variant="secondary"
          size="sm"
          className="self-start"
          onClick={() => {
            setRows((all) => [...all, { ...EMPTY }]);
            setKeys((all) => [...all, Math.max(-1, ...all) + 1]);
          }}
        >
          Add a theme
        </Button>
      ) : null}
    </fieldset>
  );
}
