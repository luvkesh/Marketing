"use client";

import { Field, Select } from "@mos/ui";
import { useEffect, useState } from "react";

import { type ThemeOption, themesFor } from "@/lib/calendar-work";

/**
 * "Main theme" in the entry form: only the themes of the approved strategy covering the day
 * chosen in the same form (bug t1-11: every strategy's themes were offered and the save was
 * then refused). It follows the Day field as it changes.
 */
export function ThemeSelect({
  id,
  dateId,
  options,
  value,
  currentLabel,
}: {
  id: string;
  dateId: string;
  options: readonly ThemeOption[];
  value: string | null | undefined;
  /** The name of the entry's current theme, when no strategy offers it any more. */
  currentLabel?: string;
}) {
  const [day, setDay] = useState("");
  useEffect(() => {
    const input = document.getElementById(dateId) as HTMLInputElement | null;
    if (!input) return;
    const read = () => setDay(input.value);
    read();
    const form = input.form;
    const onReset = () => window.setTimeout(read, 0);
    input.addEventListener("input", read);
    input.addEventListener("change", read);
    form?.addEventListener("reset", onReset);
    return () => {
      input.removeEventListener("input", read);
      input.removeEventListener("change", read);
      form?.removeEventListener("reset", onReset);
    };
  }, [dateId]);
  const shown = themesFor(options, day, value);
  if (value && !shown.some((o) => o.id === value)) shown.push({ id: value, label: currentLabel ?? value });
  const none = day !== "" && shown.length === 0;
  return (
    <Field
      id={id}
      label="Main theme"
      hint={none ? "No approved strategy covers this day, so there is no theme to pick." : "From the approved strategy covering the day."}
    >
      <Select id={id} name="pillar_key" defaultValue={value ?? ""}>
        <option value="">None</option>
        {shown.map((o) => (
          <option key={o.id} value={o.id}>
            {o.label}
          </option>
        ))}
      </Select>
    </Field>
  );
}
