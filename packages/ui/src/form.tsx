import { Label as LabelPrimitive } from "radix-ui";
import type {
  ComponentProps,
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";

import { cn } from "./cn";
import { EmptyMarkedInput } from "./empty-marked-input";

const control = [
  "w-full rounded-xl border border-border/80 bg-field px-3.5 text-[16px] text-fg sm:pointer-fine:text-[14px] placeholder:text-fg-muted/70",
  "transition-[border-color,box-shadow] duration-150 ease-soft",
  "hover:border-fg-muted/40 focus-visible:border-focus focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-focus/25",
  "disabled:cursor-not-allowed disabled:opacity-60",
  "aria-[invalid=true]:border-danger aria-[invalid=true]:ring-danger/20",
].join(" ");

/** Fields Safari draws as a value even when empty: they mark the empty state (EmptyMarkedInput). */
const DATE_TYPES = new Set(["date", "datetime-local", "time", "month", "week"]);

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  // A file field draws its own "Choose file" button (mos-file), big enough to tap.
  const file = props.type === "file";
  if (props.type && DATE_TYPES.has(props.type)) return <EmptyMarkedInput className={cn(control, "h-10", className)} {...props} />;
  return <input className={cn(control, file ? "mos-file h-auto min-h-10 py-1" : "h-10", className)} {...props} />;
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn(control, "min-h-24 py-2", className)} {...props} />;
}

export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(control, "mos-select h-10", className)} {...props} />;
}

export function Label({ className, ...props }: ComponentProps<typeof LabelPrimitive.Root>) {
  return (
    <LabelPrimitive.Root className={cn("text-[13px] font-medium text-fg", className)} {...props} />
  );
}

/** Label + control + optional hint or error, wired for screen readers. */
export function Field({
  id,
  label,
  hint,
  error,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {error ? (
        <p id={`${id}-error`} className="text-[13px] text-danger" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="text-[13px] text-fg-muted">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
