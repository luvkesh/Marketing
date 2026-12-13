"use client";

import { Button, InlineAlert, cn } from "@mos/ui";
import { useActionState, useMemo, useState, useTransition } from "react";

import type { FormState } from "@/lib/form";
import { previewPercentages } from "@/lib/weights";

const PALETTE = ["#2f5bea", "#1a7f4b", "#9a6200", "#c42b2b", "#2463a6", "#7a4cc2", "#0f7c80", "#a33d7a"];

export interface AllocatorObjective {
  id: string;
  name: string;
  raw: number;
}

/**
 * Sliders capture raw importance (0-100 each). The bar shows the normalized split live;
 * a raw total above or below 100% is informational, never an error (UI_UX §6).
 */
export function WeightAllocator({
  objectives,
  savedVersion,
  action,
}: {
  objectives: AllocatorObjective[];
  savedVersion: number | null;
  action: (state: FormState, formData: FormData) => Promise<FormState>;
}) {
  const [raw, setRaw] = useState<Record<string, number>>(
    Object.fromEntries(objectives.map((o) => [o.id, o.raw])),
  );
  const [state, formAction, pending] = useActionState(action, {});
  const [, startTransition] = useTransition();
  const total = Object.values(raw).reduce((a, b) => a + b, 0);
  const preview = useMemo(() => previewPercentages(raw), [raw]);
  const set = (id: string, value: number) =>
    setRaw((r) => ({ ...r, [id]: Math.max(0, Math.min(100, Math.round(value) || 0)) }));

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        startTransition(() => formAction(data));
      }}
      className="flex flex-col gap-5"
    >
      <div
        className="flex h-3 w-full overflow-hidden rounded-sm bg-surface-muted"
        role="img"
        aria-label="Normalized split"
      >
        {objectives.map((o, i) => (
          <div
            key={o.id}
            style={{ width: `${preview?.[o.id] ?? 0}%`, background: PALETTE[i % PALETTE.length] }}
          />
        ))}
      </div>
      <ul className="flex flex-col gap-4">
        {objectives.map((o, i) => (
          <li key={o.id} className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1">
            <label htmlFor={`range-${o.id}`} className="flex items-center gap-2 text-sm font-medium">
              <span
                aria-hidden
                className="inline-block size-2.5 rounded-full"
                style={{ background: PALETTE[i % PALETTE.length] }}
              />
              {o.name}
            </label>
            <span className="text-right text-sm tabular-nums text-fg-muted">
              {preview ? `${(preview[o.id] ?? 0).toFixed(1)}%` : "-"}
            </span>
            <input
              id={`range-${o.id}`}
              type="range"
              min={0}
              max={100}
              step={1}
              value={raw[o.id] ?? 0}
              onChange={(e) => set(o.id, Number(e.target.value))}
              className="w-full accent-[var(--mos-accent)]"
            />
            <input
              aria-label={`${o.name} raw importance`}
              name={`w:${o.id}`}
              type="number"
              min={0}
              max={100}
              value={raw[o.id] ?? 0}
              onChange={(e) => set(o.id, Number(e.target.value))}
              className="h-8 w-20 rounded-md border border-border bg-surface px-2 text-right text-sm tabular-nums"
            />
          </li>
        ))}
      </ul>
      <p className={cn("text-[13px]", total === 0 ? "text-danger" : "text-fg-muted")}>
        {total === 0
          ? "Give at least one objective some importance."
          : `Raw total ${total}% → normalized to 100%. Saved weights are always normalized.`}
      </p>
      {state.error ? <InlineAlert tone="danger" title={state.error} /> : null}
      {state.ok ? <InlineAlert tone="success" title={state.ok} /> : null}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={pending || total === 0}>
          {pending ? "Saving…" : "Save weights"}
        </Button>
        <span className="text-[13px] text-fg-muted">
          {savedVersion ? `Current: version ${savedVersion}` : "Not saved yet"}
        </span>
      </div>
    </form>
  );
}
