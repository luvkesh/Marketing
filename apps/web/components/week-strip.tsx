"use client";

import { useEffect, useState } from "react";

const DAYS = [
  "Day 1",
  "Day 2",
  "Day 3",
  "Day 4",
  "Day 5",
  "Day 6",
  "Day 7",
] as const;

/**
 * The next seven videos as a strip of day slots, each opening on one ticked line, in turn
 * (mos-week). It follows the tick boxes of the form it belongs to (`form`), so ticking a
 * line fills the next empty day; a day with no line ticked for it shows as an empty slot.
 */
export function WeekStrip({
  form,
  lines,
  initial,
}: {
  form: string;
  lines: readonly { id: string; text: string }[];
  initial: readonly string[];
}) {
  const [ticked, setTicked] = useState<readonly string[]>(initial);
  useEffect(() => {
    const read = () => {
      const boxes = document.querySelectorAll<HTMLInputElement>(
        `input[type="checkbox"][form="${form}"]`,
      );
      setTicked(
        Array.from(boxes)
          .filter((b) => b.checked)
          .map((b) => b.value),
      );
    };
    document.addEventListener("change", read);
    return () => document.removeEventListener("change", read);
  }, [form]);
  const text = new Map(lines.map((l) => [l.id, l.text]));
  const days = DAYS.map((name, i) => ({
    name,
    line: ticked[i] ? (text.get(ticked[i]!) ?? null) : null,
  }));
  return (
    <ol className="mos-week" aria-label="Your next 7 videos">
      {days.map((d) => (
        <li
          key={d.name}
          className="mos-week-day"
          data-empty={d.line ? undefined : ""}
        >
          <span className="mos-week-name">{d.name}</span>
          <span className="mos-week-slot">
            {d.line ? `“${d.line}”` : "Tick a line"}
          </span>
        </li>
      ))}
    </ol>
  );
}
