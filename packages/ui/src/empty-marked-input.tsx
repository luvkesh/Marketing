"use client";

import { type InputHTMLAttributes, useEffect, useRef } from "react";

/**
 * A date or time input that says when it is empty (data-empty), so the library can draw the
 * empty state muted. Safari draws an empty date field as today's date (12/22/2026), which in
 * dark mode looked exactly like a chosen day (css/app.css, "Empty date fields").
 */
export function EmptyMarkedInput(props: InputHTMLAttributes<HTMLInputElement>) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const input = ref.current;
    if (!input) return;
    const mark = () => {
      if (input.value) delete input.dataset.empty;
      else input.dataset.empty = "true";
    };
    // A form reset changes the value after the reset event, so read it on the next tick.
    const later = () => window.setTimeout(mark, 0);
    mark();
    input.addEventListener("input", mark);
    input.addEventListener("change", mark);
    const form = input.form;
    form?.addEventListener("reset", later);
    return () => {
      input.removeEventListener("input", mark);
      input.removeEventListener("change", mark);
      form?.removeEventListener("reset", later);
    };
  }, []);
  const empty = !(props.value ?? props.defaultValue);
  return <input ref={ref} data-empty={empty ? "true" : undefined} {...props} />;
}
