import { Label as LabelPrimitive } from "radix-ui";
import type { ComponentProps, InputHTMLAttributes, ReactNode } from "react";

import { cn } from "./cn";
import { EmptyAwareInput } from "./date-input";
import { control } from "./field-control";

/** Types whose empty field the browser may draw as if filled in (see `DateInput`). */
const DATE_TYPES = new Set(["date", "datetime-local", "time", "month", "week"]);

export function Input({
  className,
  ...props
}: InputHTMLAttributes<HTMLInputElement>) {
  if (props.type && DATE_TYPES.has(props.type)) {
    return (
      <EmptyAwareInput
        className={cn(control, "mos-date h-10", className)}
        {...props}
      />
    );
  }
  // A file field draws its own "Choose file" button (mos-file), big enough to tap.
  const file = props.type === "file";
  return (
    <input
      className={cn(
        control,
        file ? "mos-file h-auto min-h-10 py-1" : "h-10",
        className,
      )}
      {...props}
    />
  );
}

/** The text box grows with its text (a client part: it has a fallback where CSS cannot). */
export { Textarea } from "./textarea";

export function Select({ className, ...props }: ComponentProps<"select">) {
  return (
    <select className={cn(control, "mos-select h-10", className)} {...props} />
  );
}

export function Label({
  className,
  ...props
}: ComponentProps<typeof LabelPrimitive.Root>) {
  return (
    <LabelPrimitive.Root
      className={cn("text-[0.8125rem] font-medium text-fg", className)}
      {...props}
    />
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
        <p id={`${id}-error`} className="text-[0.8125rem] text-danger" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="text-[0.8125rem] text-fg-muted">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
