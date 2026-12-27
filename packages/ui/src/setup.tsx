import { Check, Sparkles } from "lucide-react";
import { type ComponentProps, type CSSProperties, type ReactNode, useId } from "react";

import { cn } from "./cn";

/**
 * The setup kit (owner, 2026-12-20: setup must be "super interesting" and AI-driven, after a
 * set of playful travel-planner references). Styles are in css/setup.css; every part is on
 * /css-lib. Choices are real radio buttons and checkboxes under the styling, so a plain form
 * posts them without JavaScript and the chosen look comes from CSS `:has(:checked)`.
 * Pictures (`art`, `icon`) are decoration: labels carry the meaning.
 */

export type RailStep = {
  key: string;
  label: string;
  href: string;
  state: "done" | "todo";
  /** The step on screen; a done step can be the current one too. */
  current?: boolean;
  art?: ReactNode;
};

/** The progress rail: each step with a dot (a tick once done), and a bar of how far along. */
export function StepRail({
  steps,
  title,
  note,
  className,
}: {
  steps: readonly RailStep[];
  title: string;
  /** A short line under the title, e.g. "About 3 minutes". */
  note?: string;
  className?: string;
}) {
  const done = steps.filter((s) => s.state === "done").length;
  return (
    // min-w-0 and a row that scrolls on its own: on a 320 px phone the seven dots no longer
    // widen the page (the page grid's column used to grow to the row's width).
    <nav aria-label={title} className={cn("mos-rail mos-liquid min-w-0", className)}>
      <div className="mb-3 px-2">
        <p className="text-[0.8125rem] font-semibold text-fg">{title}</p>
        {note ? <p className="text-[0.75rem] text-fg-muted">{note}</p> : null}
        <div className="mos-rail-meter mt-2" aria-hidden="true">
          <span style={{ width: `${Math.round((done / Math.max(steps.length, 1)) * 100)}%` }} />
        </div>
      </div>
      <ol className="flex flex-col gap-1.5 max-lg:flex-row max-lg:justify-between max-lg:gap-1 max-lg:overflow-x-auto">
        {steps.map((s, i) => (
          <li key={s.key} data-state={s.state} data-current={s.current ? "" : undefined}>
            <a href={s.href} className="mos-rail-step" aria-current={s.current ? "step" : undefined}>
              <span className="mos-rail-dot" aria-hidden="true">
                {s.state === "done" ? <Check className="size-3.5" strokeWidth={3} /> : (s.art ?? i + 1)}
              </span>
              {/* Below lg the rail is one row: on a tablet only the current step keeps its words, so
                  the row fits and shows where the person is; on a phone every step is a dot. */}
              <span className={cn("min-w-0 truncate", s.current ? "max-sm:sr-only" : "max-lg:sr-only")}>{s.label}</span>
              {s.state === "done" ? <span className="sr-only">(done)</span> : null}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}

/** "From your website": marks an answer the AI filled in for the person to check. */
export function AiBadge({ children = "From your website", className }: { children?: ReactNode; className?: string }) {
  return (
    <span className={cn("mos-ai-badge", className)}>
      <Sparkles aria-hidden="true" />
      {children}
    </span>
  );
}

/** One question per card: a 3D picture, the question, one line of help and the answer. */
export function QuestionCard({
  title,
  hint,
  art,
  badge,
  stacked = false,
  children,
  className,
  headingLevel = 2,
  ...props
}: Omit<ComponentProps<"section">, "title"> & {
  title: string;
  hint?: ReactNode;
  art?: ReactNode;
  /** Shown beside the title, e.g. an `AiBadge`. */
  badge?: ReactNode;
  /** A second card peeks out behind this one. */
  stacked?: boolean;
  headingLevel?: 2 | 3;
}) {
  const id = useId();
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <section
      aria-labelledby={props["aria-label"] ? undefined : `${id}-title`}
      data-stacked={stacked ? "" : undefined}
      className={cn("mos-question mos-liquid flex flex-col gap-5", className)}
      {...props}
    >
      <div className="flex flex-col gap-3">
        {art ? (
          <span aria-hidden="true" className="mos-question-art">
            {art}
          </span>
        ) : null}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <Heading id={`${id}-title`} className="text-[1.375rem] font-semibold tracking-tight text-fg wrap-anywhere sm:text-2xl">
            {title}
          </Heading>
          {badge}
        </div>
        {hint ? <p className="-mt-1.5 text-[0.9375rem] text-fg-muted">{hint}</p> : null}
      </div>
      {children}
    </section>
  );
}

export type PictureOption = {
  value: string;
  label: string;
  hint?: string;
  /** A big 3D picture, e.g. `<Art name="…" size={64} />`. */
  icon?: ReactNode;
  glow?: "emerald" | "gold" | "blue" | "rose" | "violet";
  /** A small badge over the tile, e.g. "Suggested". */
  badge?: ReactNode;
  disabled?: boolean;
};

/** Big picture tiles that glow when chosen; `round` makes them circles. */
export function PictureChoice({
  name,
  legend,
  hideLegend = false,
  options,
  multiple = false,
  defaultValue,
  round = false,
  required = false,
  className,
}: {
  name: string;
  legend: string;
  hideLegend?: boolean;
  options: readonly PictureOption[];
  multiple?: boolean;
  defaultValue?: string | readonly string[];
  round?: boolean;
  required?: boolean;
  className?: string;
}) {
  const id = useId();
  const chosen = (v: string) => (typeof defaultValue === "string" ? defaultValue === v : (defaultValue ?? []).includes(v));
  return (
    <fieldset className={cn("min-w-0", className)}>
      <legend className={hideLegend ? "sr-only" : "mb-2 text-[0.8125rem] font-medium text-fg"}>{legend}</legend>
      {/* The size container the grid's even rows are measured on (css/setup.css). */}
      <div className="@container">
        <div className="mos-picture-grid" data-round={round ? "" : undefined} data-count={options.length}>
          {options.map((o, i) => (
            <label key={o.value} className="mos-picture" data-glow={o.glow && o.glow !== "emerald" ? o.glow : undefined}>
              <input
                type={multiple ? "checkbox" : "radio"}
                name={name}
                value={o.value}
                defaultChecked={chosen(o.value)}
                disabled={o.disabled}
                required={required && !multiple}
                aria-describedby={o.hint ? `${id}-${i}-hint` : undefined}
              />
              <span className="mos-picture-tick" aria-hidden="true">
                <Check className="size-3" strokeWidth={3.5} />
              </span>
              {o.badge ? <span className="absolute left-1/2 top-2 -translate-x-1/2">{o.badge}</span> : null}
              {o.icon ? (
                <span aria-hidden="true" className="mos-picture-art">
                  {o.icon}
                </span>
              ) : null}
              <span className="flex flex-col gap-0.5">
                <span className="text-[0.9375rem] font-semibold leading-tight text-fg">{o.label}</span>
                {o.hint ? (
                  <span id={`${id}-${i}-hint`} className="text-[0.75rem] leading-snug text-fg-muted">
                    {o.hint}
                  </span>
                ) : null}
              </span>
            </label>
          ))}
        </div>
      </div>
    </fieldset>
  );
}

export type ChipOption = { value: string; label: string; emoji?: string; disabled?: boolean };

/** Chips to pick one or, with `multiple`, several. */
export function ChipChoice({
  name,
  legend,
  hideLegend = false,
  options,
  multiple = true,
  defaultValue,
  className,
  children,
}: {
  name: string;
  legend: string;
  hideLegend?: boolean;
  options: readonly ChipOption[];
  multiple?: boolean;
  defaultValue?: readonly string[];
  className?: string;
  /** More chips after the options, e.g. a `ChipInput`'s "Add your own". */
  children?: ReactNode;
}) {
  return (
    <fieldset className={cn("min-w-0", className)}>
      <legend className={hideLegend ? "sr-only" : "mb-2 text-[0.8125rem] font-medium text-fg"}>{legend}</legend>
      <div className="mos-chips">
        {options.map((o) => (
          <label key={o.value} className="mos-chip">
            <input
              type={multiple ? "checkbox" : "radio"}
              name={name}
              value={o.value}
              defaultChecked={(defaultValue ?? []).includes(o.value)}
              disabled={o.disabled}
            />
            {o.emoji ? (
              <span aria-hidden="true" className="mos-chip-emoji">
                {o.emoji}
              </span>
            ) : null}
            {o.label}
          </label>
        ))}
        {children}
      </div>
    </fieldset>
  );
}

/** A hand-written note from the AI team, in a speech bubble. */
export function HintBubble({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p className={cn("mos-hint", className)}>
      <Sparkles aria-hidden="true" />
      <span>{children}</span>
    </p>
  );
}

/** The glass bar under a step: Back on the left; skip, a hint and the main button on the right. */
export function StepBar({
  start,
  children,
  className,
  flat = false,
}: {
  start?: ReactNode;
  children: ReactNode;
  className?: string;
  /** For a short step: the bar sits at the end of the card, flat in it, not as a floating glass pill. */
  flat?: boolean;
}) {
  return (
    <div className={cn("mos-step-bar", !flat && "mos-bar", className)} data-flat={flat ? "" : undefined}>
      <div className="flex items-center gap-3">{start}</div>
      <div className="flex flex-wrap items-center justify-end gap-3">{children}</div>
    </div>
  );
}

/** Pictures circling a centre piece; `busy` spins faster and breathes, for "reading your site". */
export function Orbit({
  centre,
  items,
  busy = false,
  className,
}: {
  centre: ReactNode;
  items: readonly ReactNode[];
  busy?: boolean;
  className?: string;
}) {
  return (
    <div aria-hidden="true" className={cn("mos-orbit", className)} data-busy={busy ? "" : undefined}>
      <div className="mos-orbit-centre">{centre}</div>
      <div className="mos-orbit-clip">
        <div className="mos-orbit-ring">
          {items.map((item, i) => (
            <span key={i} className="mos-orbit-item" style={{ "--angle": `${(360 / items.length) * i}deg` } as CSSProperties}>
              <span>{item}</span>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

/** What a long job is doing, line by line: done (tick), working (spinner) or waiting. */
export function ScanChecklist({
  items,
  label,
  className,
}: {
  items: readonly { label: string; state: "done" | "working" | "waiting" }[];
  label: string;
  className?: string;
}) {
  return (
    <ul aria-label={label} className={cn("mos-scan-list", className)}>
      {items.map((item) => (
        <li key={item.label} data-state={item.state}>
          <span className="mos-scan-mark" aria-hidden="true">
            {item.state === "done" ? <Check className="size-3.5" strokeWidth={3} /> : null}
          </span>
          {item.label}
          <span className="sr-only">{item.state === "done" ? " (done)" : item.state === "working" ? " (working)" : ""}</span>
        </li>
      ))}
    </ul>
  );
}
