"use client";

import { Field, Select } from "@mos/ui";
import { useState } from "react";

export interface PickerKpi {
  key: string;
  name: string;
  direction: string;
}

export interface PickerGroup {
  label: string;
  items: PickerKpi[];
}

const DIRECTION: Record<string, string> = {
  higher_is_better: "Higher is better: the target should be above the starting point.",
  lower_is_better: "Lower is better: the target should be below the starting point.",
};

/**
 * The goal's "Number to track": names only in the list (so the closed box shows the name),
 * and whether higher or lower is better under it, for the number chosen.
 */
export function KpiPicker({ groups, initial }: { groups: PickerGroup[]; initial?: string }) {
  const all = groups.flatMap((g) => g.items);
  const [chosen, setChosen] = useState(initial ?? all[0]?.key ?? "");
  const direction = all.find((k) => k.key === chosen)?.direction ?? "";
  return (
    <Field id="kpi_key" label="Number to track" hint={DIRECTION[direction]}>
      <Select id="kpi_key" name="kpi_key" value={chosen} onChange={(e) => setChosen(e.target.value)}>
        {groups.map((g) => (
          <optgroup key={g.label} label={g.label}>
            {g.items.map((k) => (
              <option key={`${g.label}-${k.key}`} value={k.key}>
                {k.name}
              </option>
            ))}
          </optgroup>
        ))}
      </Select>
    </Field>
  );
}
