"use client";

import { type InputHTMLAttributes, useState } from "react";

import { cn } from "./cn";
import { Input } from "./form";

/**
 * A date field that looks empty while it is empty. Safari paints today's date into an empty
 * date field, so a person reads "valid from today"; `data-empty` lets the library (.mos-date in
 * styles.css) hide that until the field is focused or a date is picked.
 */
export function DateInput({ className, defaultValue, onInput, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  const [empty, setEmpty] = useState(!defaultValue);
  return (
    <Input
      type="date"
      className={cn("mos-date", className)}
      defaultValue={defaultValue}
      data-empty={empty ? "true" : undefined}
      onInput={(e) => {
        setEmpty(!e.currentTarget.value);
        onInput?.(e);
      }}
      {...props}
    />
  );
}
