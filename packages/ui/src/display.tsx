import { CircleAlert, CircleCheck, Info, TriangleAlert, type LucideIcon } from "lucide-react";
import type { HTMLAttributes, ReactNode } from "react";

import { cn } from "./cn";

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      data-slot="card"
      className={cn(
        "mos-liquid rounded-[22px] p-5 transition-shadow duration-200 ease-soft",
        className,
      )}
      {...props}
    />
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <div data-slot="page-header" className="mos-glass mb-8 flex flex-wrap items-center justify-between gap-4 p-5 sm:px-8 sm:py-7">
      {/* Grows from 20rem: a long title wraps inside it instead of pushing the actions (a
          status badge) onto a line of their own under the picture. */}
      <div className="flex min-w-0 flex-[1_1_20rem] flex-col items-start gap-3 sm:flex-row sm:items-center sm:gap-5">
        {/* Empty unless the app gives the page a picture (--page-art); see css/app.css. */}
        <span data-slot="page-art" aria-hidden="true" />
        {/* max-w-full: in the phone's column a long name or address must wrap, not widen the page. */}
        <div className="min-w-0 max-w-full">
          <h1 className="text-2xl leading-tight font-semibold tracking-tight text-balance wrap-break-word sm:text-3xl">{title}</h1>
          {description ? (
            <p className="mt-2 max-w-2xl text-[0.9375rem] leading-relaxed text-pretty wrap-break-word text-fg-muted">{description}</p>
          ) : null}
        </div>
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}

/* Words on a tint use the tone's -strong shade where the plain one is too light on it. */
const tones = {
  neutral: "border-border bg-surface-muted text-fg-muted",
  info: "border-info/25 bg-info/10 text-info-strong",
  accent: "border-accent/25 bg-accent/10 text-accent-strong",
  success: "border-success/25 bg-success/10 text-success-strong",
  warning: "border-warning/25 bg-warning/10 text-warning-strong",
  danger: "border-danger/25 bg-danger/10 text-danger-strong",
} as const;

export type Tone = keyof typeof tones;

/**
 * Status chip. Always carries text, never colour alone (WCAG 1.4.1).
 *
 * A status is a word or two and stays on one line. `wrap` is for a chip that
 * holds someone's own words (a title, an idea, a link): it may run onto more
 * lines instead of running out of its card.
 */
export function Badge({ tone = "neutral", wrap = false, children }: { tone?: Tone; wrap?: boolean; children: ReactNode }) {
  return (
    <span
      data-slot="badge"
      className={cn(
        "inline-flex w-fit max-w-full items-center gap-1 rounded-full border px-2 py-0.5 text-[0.75rem] font-medium whitespace-nowrap",
        wrap && "max-w-full rounded-[12px] whitespace-normal wrap-anywhere",
        tones[tone],
      )}
    >
      {children}
    </span>
  );
}

const ALERT_ICON: Record<Exclude<Tone, "neutral" | "accent">, LucideIcon> = {
  info: Info,
  success: CircleCheck,
  warning: TriangleAlert,
  danger: CircleAlert,
};

const textTones = {
  info: "text-info",
  success: "text-success",
  warning: "text-warning",
  danger: "text-danger",
} as const;

export function InlineAlert({
  tone = "info",
  title,
  children,
  compact = false,
}: {
  tone?: Exclude<Tone, "neutral" | "accent">;
  title: string;
  children?: ReactNode;
  /** One short line beside a button, with no box (a box there pushes the button to a new line). */
  compact?: boolean;
}) {
  const Icon = ALERT_ICON[tone];
  if (compact && !children) {
    return (
      <p
        data-slot="alert"
        data-compact=""
        role={tone === "danger" ? "alert" : "status"}
        className={cn("inline-flex items-center gap-1.5 text-[0.8125rem] font-medium animate-in fade-in-0 duration-200", textTones[tone])}
      >
        <Icon aria-hidden="true" className="size-4 shrink-0" />
        <span className="min-w-0 wrap-anywhere">{title}</span>
      </p>
    );
  }
  return (
    <div
      data-slot="alert"
      role={tone === "danger" ? "alert" : "status"}
      className={cn(
        "flex gap-3 rounded-2xl border p-4 animate-in fade-in-0 duration-200",
        tones[tone],
      )}
    >
      <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0">
        <p className="text-sm font-medium wrap-anywhere">{title}</p>
        {children ? <div className="mt-1 text-sm text-fg wrap-anywhere">{children}</div> : null}
      </div>
    </div>
  );
}

export function EmptyState({
  title,
  icon: Icon,
  art,
  children,
}: {
  title: string;
  /** An optional lucide icon shown above the title, when the page has no picture. */
  icon?: LucideIcon;
  /** A picture shown above the title instead of the page's own (apps/web passes a 3D one). */
  art?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div
      data-slot="empty-state"
      className="mos-liquid flex flex-col items-center rounded-[22px] px-6 py-10 text-center"
    >
      {art ? (
        <span className="mb-3">{art}</span>
      ) : (
        // The app fills this with the page's picture (--page-art), which then replaces the icon.
        <span data-slot="empty-art" aria-hidden="true">
          {Icon ? (
            <span className="mb-3 flex size-10 items-center justify-center rounded-full bg-accent-soft text-accent-strong">
              <Icon aria-hidden="true" className="size-5" />
            </span>
          ) : null}
        </span>
      )}
      <p className="font-medium">{title}</p>
      {children ? <div className="mt-2 max-w-md text-sm text-fg-muted">{children}</div> : null}
    </div>
  );
}
