"use client";

import type { InputHTMLAttributes } from "react";

import { cn } from "./cn";
import { Input } from "./form";

/**
 * A date field that looks empty while it is empty. Safari paints today's date into an empty
 * date field, so a person reads "valid from today"; `data-empty` (set by the library Input for
 * every date and time field, empty-marked-input.tsx) lets the library (.mos-date in styles.css)
 * hide that until the field is focused or a date is picked.
 */
export function DateInput({ className, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  return <Input type="date" className={cn("mos-date", className)} {...props} />;
}
