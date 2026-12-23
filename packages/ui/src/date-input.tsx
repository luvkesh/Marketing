"use client";

import { type InputHTMLAttributes, useEffect, useRef, useState } from "react";

import { Input } from "./form";

/**
 * A date or time field that says when it is empty (`data-empty`), so the library's CSS can
 * hide what Safari draws in an empty one: today's date and 12:30 PM, which looks like a real
 * value (w1 #3). Marked from the starting value, then from what the person types, and again
 * when the form resets (React resets a form after its action). Used by `Input` for every date
 * and time type, so every such field gets it; `DateInput` below is the date-only shorthand.
 */
export function EmptyAwareInput({ value, defaultValue, onChange, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  const ref = useRef<HTMLInputElement>(null);
  const [typedEmpty, setTypedEmpty] = useState(!defaultValue);
  const empty = value !== undefined ? !value : typedEmpty;
  useEffect(() => {
    const input = ref.current;
    if (!input) return;
    // A value the browser restored (back and forward) counts too.
    setTypedEmpty(!input.value);
    const form = input.form;
    if (!form) return;
    // The reset event fires before the fields take their starting values again.
    const reset = () => window.setTimeout(() => setTypedEmpty(!input.value), 0);
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, []);
  return (
    <input
      ref={ref}
      value={value}
      defaultValue={defaultValue}
      data-empty={empty ? "" : undefined}
      onChange={(event) => {
        setTypedEmpty(!event.currentTarget.value);
        onChange?.(event);
      }}
      {...props}
    />
  );
}

/**
 * A date field that looks empty while it is empty (a shorthand for `Input type="date"`, which
 * already marks an empty date field through `EmptyAwareInput`).
 */
export function DateInput(props: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  return <Input type="date" {...props} />;
}
