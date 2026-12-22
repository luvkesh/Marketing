"use client";

import { useEffect, useRef, useState } from "react";

import { overlaps } from "@/lib/strategy";

export interface GoalChoice {
  id: string;
  name: string;
  start: string;
  end: string;
}

/**
 * "Goals it serves": only the goals whose dates overlap the strategy's period, read from the
 * form's From and To while they are typed (all goals until both are set). A goal already
 * linked stays choosable.
 */
export function StrategyGoalChoices({
  goals,
  idPrefix,
  checked = [],
  period,
}: {
  goals: GoalChoice[];
  idPrefix: string;
  checked?: string[];
  /** A fixed period (a draft being edited); else the form's period_start and period_end. */
  period?: { start: string; end: string };
}) {
  const ref = useRef<HTMLFieldSetElement>(null);
  const [typed, setTyped] = useState<{ start: string; end: string } | null>(null);
  useEffect(() => {
    const form = ref.current?.form;
    if (!form || period) return;
    const read = () => {
      const start = (form.elements.namedItem("period_start") as HTMLInputElement | null)?.value ?? "";
      const end = (form.elements.namedItem("period_end") as HTMLInputElement | null)?.value ?? "";
      setTyped(start && end ? { start, end } : null);
    };
    const clear = () => setTyped(null);
    read();
    form.addEventListener("input", read);
    form.addEventListener("reset", clear);
    return () => {
      form.removeEventListener("input", read);
      form.removeEventListener("reset", clear);
    };
  }, [period]);
  const within = period ?? typed;
  const shown = goals.filter((g) => checked.includes(g.id) || !within || overlaps(within, g));
  const hidden = goals.length - shown.length;
  return (
    <fieldset ref={ref} className="flex flex-col gap-1.5">
      <legend className="mb-1 text-[13px] font-medium">Goals it serves</legend>
      {goals.length === 0 ? <p className="text-[13px] text-fg-muted">No active goals yet. Add one under Goals.</p> : null}
      {shown.map((o) => (
        <label key={o.id} htmlFor={`${idPrefix}-objective-${o.id}`} className="flex items-start gap-2 text-[13px]">
          <input
            id={`${idPrefix}-objective-${o.id}`}
            type="checkbox"
            name="objective"
            value={o.id}
            defaultChecked={checked.includes(o.id)}
            className="mt-0.5 shrink-0"
          />
          <span className="min-w-0 wrap-anywhere">{o.name}</span>
        </label>
      ))}
      {hidden > 0 ? (
        <p className="text-[12px] text-fg-muted">
          {hidden === 1 ? "1 goal is" : `${hidden} goals are`} left out: {hidden === 1 ? "its" : "their"} dates do not overlap this period.
        </p>
      ) : null}
    </fieldset>
  );
}
