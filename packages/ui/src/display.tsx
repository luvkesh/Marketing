import { CircleAlert, CircleCheck, Info, TriangleAlert, type LucideIcon } from "lucide-react";
import type { HTMLAttributes, ReactNode } from "react";

import { cn } from "./cn";

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      data-slot="card"
      className={cn(
        "rounded-[22px] border border-border/70 bg-surface-raised p-5 shadow-xs transition-shadow duration-200 ease-soft",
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
    <div data-slot="page-header" className="mos-glass mb-8 flex flex-wrap items-center justify-between gap-4 p-6 sm:px-8 sm:py-7">
      <div className="flex min-w-0 items-center gap-5">
        {/* Empty unless the app gives the page a picture (--page-art); see apps/web globals.css. */}
        <span data-slot="page-art" aria-hidden="true" />
        <div className="min-w-0">
          <h1 className="text-[1.75rem] leading-tight font-semibold tracking-tight text-balance sm:text-3xl">{title}</h1>
          {description ? (
            <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-pretty text-fg-muted">{description}</p>
          ) : null}
        </div>
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}

const tones = {
  neutral: "border-border bg-surface-muted text-fg-muted",
  info: "border-info/25 bg-info/10 text-info",
  accent: "border-accent/25 bg-accent/10 text-accent",
  success: "border-success/25 bg-success/10 text-success",
  warning: "border-warning/25 bg-warning/10 text-warning",
  danger: "border-danger/25 bg-danger/10 text-danger",
} as const;

export type Tone = keyof typeof tones;

/** Status chip. Always carries text, never colour alone (WCAG 1.4.1). */
export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span
      data-slot="badge"
      className={cn(
        "inline-flex w-fit items-center gap-1 rounded-full border px-2 py-0.5 text-[12px] font-medium whitespace-nowrap",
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

export function InlineAlert({
  tone = "info",
  title,
  children,
}: {
  tone?: Exclude<Tone, "neutral" | "accent">;
  title: string;
  children?: ReactNode;
}) {
  const Icon = ALERT_ICON[tone];
  return (
    <div
      data-slot="alert"
      role={tone === "danger" ? "alert" : "status"}
      className={cn(
        "flex gap-3 rounded-md border p-3.5 animate-in fade-in-0 duration-200",
        tones[tone],
      )}
    >
      <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0">
        <p className="text-sm font-medium">{title}</p>
        {children ? <div className="mt-1 text-sm text-fg">{children}</div> : null}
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
      className="flex flex-col items-center rounded-[22px] border border-dashed border-border bg-surface/60 px-6 py-10 text-center"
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
