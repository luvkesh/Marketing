"use client";

import { type KeyboardEvent, type PointerEvent, useEffect, useRef, useState } from "react";

import { formatMetric } from "@/lib/metrics";
import {
  axisLabel,
  bucketLabel,
  chartHeight,
  describePoint,
  type Granularity,
  layout,
  nearest,
  partialNote,
  summary,
  tickLabel,
  type TrendPoint,
} from "@/lib/trends";

/**
 * A KPI over time as one line (docs/UI_UX_DESIGN_SYSTEM.md TimeSeriesChart). The line breaks
 * where a point is unavailable, so a missing day never reads as zero. A crosshair follows
 * the pointer, and the arrow keys move it when the chart has focus; the readout says the
 * same in words. The table view under the chart carries every value too.
 */
export function TrendChart({
  name,
  points,
  unit,
  by,
}: {
  name: string;
  points: TrendPoint[];
  unit: string;
  by: Granularity;
}) {
  // Laid out at the card's real width, so 11px labels stay 11px on a phone. The server
  // render (and the first paint) uses 720 wide and scales; the observer then measures.
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState<number | null>(null);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => {
      const w = Math.round(el.getBoundingClientRect().width);
      if (w > 0) setWidth(w);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const l = width === null ? layout(points) : layout(points, width, chartHeight(width));
  const [active, setActive] = useState<number | null>(null);
  const currency = points.find((p) => p.currency)?.currency ?? null;
  const path = (run: number[]) => run.map((i, k) => `${k ? "L" : "M"}${l.xs[i]!.toFixed(1)} ${l.ys[i]!.toFixed(1)}`).join(" ");
  const lastPoint = l.last === null ? null : points[l.last]!;
  const endLabel = lastPoint?.value ? formatMetric(lastPoint.value, unit, lastPoint.currency) : null;
  const shown = active === null ? null : points[active]!;

  const fromPointer = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const x = ((event.clientX - box.left) / box.width) * l.width;
    setActive(nearest(l.xs, x));
  };
  // A tap picks the point under the finger (a tap sends no pointermove), and the choice
  // stays when the finger lifts: only a mouse leaving the chart clears it. Sideways drags
  // scrub; vertical swipes scroll the page (touch-pan-y).
  const onPointerLeave = (event: PointerEvent<SVGSVGElement>) => {
    if (event.pointerType === "mouse") setActive(null);
  };
  const onKey = (event: KeyboardEvent<SVGSVGElement>) => {
    const moves: Record<string, (i: number) => number> = {
      ArrowRight: (i) => Math.min(points.length - 1, i + 1),
      ArrowLeft: (i) => Math.max(0, i - 1),
      Home: () => 0,
      End: () => points.length - 1,
    };
    const move = moves[event.key];
    if (!move) return;
    event.preventDefault();
    setActive((i) => move(i ?? l.last ?? 0));
  };

  return (
    <figure className="flex flex-col gap-2">
      <div ref={box} className="relative">
        <svg
          viewBox={`0 0 ${l.width} ${l.height}`}
          className="h-auto w-full touch-pan-y select-none outline-none focus-visible:ring-2 focus-visible:ring-focus"
          role="img"
          aria-label={summary(name, points, by)}
          tabIndex={0}
          onPointerDown={fromPointer}
          onPointerMove={fromPointer}
          onPointerLeave={onPointerLeave}
          onFocus={() => setActive((i) => i ?? l.last ?? 0)}
          onBlur={() => setActive(null)}
          onKeyDown={onKey}
        >
          {l.ticks.map((t) => (
            <g key={t.value}>
              <line x1={l.plot.left} x2={l.plot.right} y1={t.y} y2={t.y} stroke="var(--color-border)" strokeWidth={1} />
              <text
                x={l.plot.left - 8}
                y={t.y}
                textAnchor="end"
                dominantBaseline="middle"
                className="fill-fg-muted text-[0.6875rem] tabular-nums"
              >
                {tickLabel(t.value, unit, currency)}
              </text>
            </g>
          ))}
          {l.xLabels.map((i) => (
            <text
              key={i}
              x={l.xs[i]}
              y={l.height - 8}
              textAnchor={points.length === 1 ? "middle" : i === 0 ? "start" : i === points.length - 1 ? "end" : "middle"}
              className="fill-fg-muted text-[0.6875rem]"
            >
              {axisLabel(points[i]!.start, by)}
            </text>
          ))}
          {l.solid.map((run) => (
            <path
              key={run[0]}
              d={path(run)}
              fill="none"
              stroke="var(--color-chart-1)"
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          ))}
          {l.dashed.map((edge) => (
            <path
              key={edge[0]}
              d={path(edge)}
              fill="none"
              stroke="var(--color-chart-1)"
              strokeWidth={2}
              strokeDasharray="4 4"
              strokeLinecap="round"
            />
          ))}
          {active !== null ? (
            <line
              x1={l.xs[active]}
              x2={l.xs[active]}
              y1={l.plot.top}
              y2={l.plot.bottom}
              stroke="var(--color-fg-muted)"
              strokeWidth={1}
            />
          ) : null}
          {l.dots.map((i) =>
            l.partial.includes(i) ? (
              // A partial bucket: hollow, so it reads as incomplete rather than as a value.
              <circle
                key={i}
                cx={l.xs[i]}
                cy={l.ys[i]!}
                r={4}
                fill="var(--color-surface-raised)"
                stroke="var(--color-chart-1)"
                strokeWidth={2}
              />
            ) : (
              <circle
                key={i}
                cx={l.xs[i]}
                cy={l.ys[i]!}
                r={4}
                fill="var(--color-chart-1)"
                stroke="var(--color-surface-raised)"
                strokeWidth={2}
              />
            ),
          )}
          {active !== null && l.ys[active] !== null ? (
            <circle
              cx={l.xs[active]}
              cy={l.ys[active]!}
              r={5}
              fill="var(--color-chart-1)"
              stroke="var(--color-surface-raised)"
              strokeWidth={2}
            />
          ) : null}
          {endLabel && l.last !== null && active === null ? (
            // The value at the end of the line, beside its dot; when it would not fit there it
            // goes above the plot's top-right corner, clear of the line.
            endLabel.length * 7 <= l.endRoom - 14 || l.xs[l.last]! + 10 + endLabel.length * 7 <= l.width ? (
              <text
                x={l.xs[l.last]! + 10}
                y={l.ys[l.last]!}
                dominantBaseline="middle"
                className="fill-fg text-[0.75rem] font-medium tabular-nums"
              >
                {endLabel}
              </text>
            ) : (
              <text
                x={l.plot.right}
                y={l.plot.top - 12}
                textAnchor="end"
                className="fill-fg text-[0.75rem] font-medium tabular-nums"
              >
                {endLabel}
              </text>
            )
          ) : null}
        </svg>
        {shown ? (
          <div
            className="pointer-events-none absolute top-0 rounded-md border border-border bg-surface-raised px-3 py-2 text-[0.8125rem] shadow-xs"
            style={
              l.xs[active!]! > l.width / 2
                ? { right: `${(1 - l.xs[active!]! / l.width) * 100}%`, marginRight: 8 }
                : { left: `${(l.xs[active!]! / l.width) * 100}%`, marginLeft: 8 }
            }
          >
            {shown.value === null ? (
              <>
                <p className="font-semibold">Unavailable</p>
                <p className="text-fg-muted">{shown.reason ?? "No reason was given."}</p>
              </>
            ) : (
              <p className="font-semibold tabular-nums">{formatMetric(shown.value, unit, shown.currency)}</p>
            )}
            <p className="text-fg-muted">
              {bucketLabel(shown.start, by)}
              {shown.provisional ? " · may still change" : ""}
            </p>
            {partialNote(shown) ? <p className="text-fg-muted">{partialNote(shown)}</p> : null}
          </div>
        ) : null}
      </div>
      <figcaption aria-live="polite" className="sr-only">
        {shown ? describePoint(shown, unit, by) : ""}
      </figcaption>
    </figure>
  );
}
