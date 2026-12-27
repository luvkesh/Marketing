"use client";

import { Button, InlineAlert, cn } from "@mos/ui";
import { type CSSProperties, useActionState, useMemo, useRef, useState, useTransition } from "react";

import type { FormState } from "@/lib/form";
import { fieldsOf } from "@/lib/form-fields";
import { resilient } from "@/lib/recovery";
import { useResilientAction } from "@/lib/use-resilient-action";
import { type PreviewState, previewPercentages } from "@/lib/weights";

const PALETTE = ["#2f5bea", "#1a7f4b", "#9a6200", "#c42b2b", "#2463a6", "#7a4cc2", "#0f7c80", "#a33d7a"];

/**
 * One item's share as shown beside its slider: its own value over the total, to one
 * decimal. Equal values always show the same share (bug sweep T1-15); the saved split is
 * rounded so it totals exactly 100%, so a share can differ from it by 0.1.
 */
export function shareShown(value: number, total: number): string {
  return (Math.round((value / total) * 1000) / 10).toFixed(1);
}

export interface AllocatorItem {
  id: string;
  name: string;
  raw: number;
  /** What the item means, shown under its slider. */
  hint?: string;
}

/**
 * Sliders capture raw importance (0-100 each). The bar shows the normalized split live;
 * a raw total above or below 100 is informational, never an error (UI_UX §6), said in
 * plain words ("Your numbers add up to 280; they are scaled to make 100%"). With
 * ``previewRanking``, a second button asks the server how the weights would rank things, saving
 * nothing.
 */
export function WeightAllocator({
  objectives,
  savedVersion,
  action,
  noun = "objective",
  savedLabel,
  previewRanking,
}: {
  objectives: AllocatorItem[];
  savedVersion: number | null;
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  noun?: string;
  /** Replaces "Current: version N" / "Not saved yet". */
  savedLabel?: string;
  previewRanking?: (state: PreviewState, formData: FormData) => Promise<PreviewState>;
}) {
  const [moved, setRaw] = useState<Record<string, number>>({});
  // What the sliders show: a value the person moved, else the item's own (saved or default).
  // An item that arrives after the page loaded (a goal just added) starts at its own value,
  // not at 0, and an item that went away is left out (bug sweep T1-01).
  const raw = useMemo(
    () => Object.fromEntries(objectives.map((o) => [o.id, moved[o.id] ?? o.raw])),
    [objectives, moved],
  );
  // A page left open across an app update reloads into the new one instead of failing.
  const { state, formProps, pending } = useResilientAction<FormState>(action, {});
  const [previewed, previewAction, previewing] = useActionState(
    resilient(previewRanking ?? (async (s: PreviewState) => s)),
    {},
  );
  const [, startTransition] = useTransition();
  const form = useRef<HTMLFormElement>(null);
  const total = Object.values(raw).reduce((a, b) => a + b, 0);
  const preview = useMemo(() => previewPercentages(raw), [raw]);
  const set = (id: string, value: number) =>
    setRaw((r) => ({ ...r, [id]: Math.max(0, Math.min(100, Math.round(value) || 0)) }));

  return (
    // The `action` is for a press made before the page is ready (see ActionForm).
    <form
      ref={form}
      {...formProps}
      className="flex flex-col gap-5"
    >
      <div
        className="flex h-3 w-full overflow-hidden rounded-sm bg-surface-muted"
        role="img"
        aria-label="Share of 100%"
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
          <li key={o.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1">
            <label htmlFor={`range-${o.id}`} className="flex min-w-0 items-center gap-2 text-sm font-medium wrap-anywhere">
              <span
                aria-hidden
                className="inline-block size-2.5 shrink-0 rounded-full"
                style={{ background: PALETTE[i % PALETTE.length] }}
              />
              <span className="min-w-0 wrap-anywhere">{o.name}</span>
            </label>
            <span className="text-right text-sm tabular-nums text-fg-muted">
              {total > 0 ? `${shareShown(raw[o.id] ?? 0, total)}%` : "-"}
            </span>
            {o.hint ? <p className="col-span-2 text-[0.75rem] text-fg-muted">{o.hint}</p> : null}
            <input
              id={`range-${o.id}`}
              type="range"
              min={0}
              max={100}
              step={1}
              value={raw[o.id] ?? 0}
              onChange={(e) => set(o.id, Number(e.target.value))}
              className="mos-range"
              style={{ "--at": (raw[o.id] ?? 0) / 100 } as CSSProperties}
            />
            <input
              aria-label={`${o.name} importance`}
              name={`w:${o.id}`}
              type="number"
              min={0}
              max={100}
              value={raw[o.id] ?? 0}
              onChange={(e) => set(o.id, Number(e.target.value))}
              className="h-8 w-20 rounded-md border border-border bg-surface px-2 text-right text-[1rem] tabular-nums sm:pointer-fine:text-sm"
            />
          </li>
        ))}
      </ul>
      <p className={cn("text-[0.8125rem]", total === 0 ? "text-danger" : "text-fg-muted")}>
        {total === 0
          ? `Give at least one ${noun} some importance.`
          : `Your numbers add up to ${total}; they are scaled to make 100%. What is saved is always the share of 100%.`}
      </p>
      {state.error ? <InlineAlert tone="danger" title={state.error} /> : null}
      {state.ok ? <InlineAlert tone="success" title={state.ok} /> : null}
      {/* Wraps in a narrow side card, so the status line is never squeezed to a word per line. */}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" disabled={pending || total === 0}>
          {pending ? "Saving…" : "Save weights"}
        </Button>
        {previewRanking ? (
          <Button
            type="button"
            variant="secondary"
            disabled={previewing || total === 0}
            onClick={() => {
              if (form.current) {
                const data = fieldsOf(form.current);
                startTransition(() => previewAction(data));
              }
            }}
          >
            {previewing ? "Previewing…" : "Preview ranking"}
          </Button>
        ) : null}
        <span className="text-[0.8125rem] whitespace-nowrap text-fg-muted">
          {savedLabel ?? (savedVersion ? `Current: version ${savedVersion}` : "Not saved yet")}
        </span>
      </div>
      {previewed.error ? <InlineAlert tone="danger" title={previewed.error} /> : null}
      {previewed.rows ? (
        <section aria-label="Preview" className="flex flex-col gap-2">
          <h3 className="text-[0.8125rem] font-medium">With these weights (nothing is saved)</h3>
          {previewed.rows.length === 0 ? (
            <p className="text-[0.8125rem] text-fg-muted">Nothing open to rank.</p>
          ) : (
            <table className="w-full text-[0.8125rem]">
              <thead className="text-left text-fg-muted">
                <tr>
                  <th className="py-1 pr-2 font-medium">#</th>
                  <th className="py-1 pr-2 font-medium">Idea</th>
                  <th className="py-1 pr-2 text-right font-medium">Now</th>
                  <th className="py-1 text-right font-medium">Preview</th>
                </tr>
              </thead>
              <tbody>
                {previewed.rows.map((row, i) => (
                  <tr key={row.id}>
                    <td className="py-1 pr-2 tabular-nums">{i + 1}</td>
                    <td className="py-1 pr-2">{row.label}</td>
                    <td className="py-1 pr-2 text-right tabular-nums">{row.now ?? "No score"}</td>
                    <td className="py-1 text-right tabular-nums">{row.then ?? "No score"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ) : null}
    </form>
  );
}
