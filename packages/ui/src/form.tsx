import { Label as LabelPrimitive } from "radix-ui";
import { cloneElement, isValidElement, type ComponentProps, type InputHTMLAttributes, type ReactNode } from "react";

import { cn } from "./cn";
import { EmptyAwareInput } from "./date-input";
import { control } from "./field-control";

/** Types whose empty field the browser may draw as if filled in (see `DateInput`). */
const DATE_TYPES = new Set(["date", "datetime-local", "time", "month", "week"]);

/**
 * Types that hold words people write. Their direction follows the text (dir="auto"), so
 * Arabic, Urdu or Hebrew reads right to left with its punctuation in place; numbers,
 * phones, emails and addresses stay left to right.
 */
const WORD_TYPES = new Set(["text", "search"]);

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
      dir={WORD_TYPES.has(props.type ?? "text") ? "auto" : undefined}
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
  // The hint or error is read with the field: the control (the child with the same id) gets
  // aria-describedby, and aria-invalid while there is an error.
  const note = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  const described =
    note && isValidElement<{ id?: string; "aria-describedby"?: string; "aria-invalid"?: boolean | "true" | "false" }>(children) &&
    children.props.id === id
      ? cloneElement(children, {
          "aria-describedby": [children.props["aria-describedby"], note].filter(Boolean).join(" "),
          ...(error ? { "aria-invalid": true } : {}),
        })
      : children;
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {described}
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
