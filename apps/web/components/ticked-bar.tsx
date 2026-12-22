"use client";

import { useEffect, useState, type ReactNode } from "react";

/** "1 contact ticked", "12 contacts ticked". */
export function tickedLine(count: number, one: string, many: string): string {
  return `${count.toLocaleString("en-IN")} ${count === 1 ? one : many} ticked`;
}

/**
 * The actions for the rows ticked in a long list (library: mos-ticked-bar). It sits at the end
 * of the list and, once a row is ticked, floats at the bottom of the screen with the count, so
 * a phone does not scroll past every row to reach it. The rows' boxes join the form by its id
 * (`form` attribute), named `name`.
 */
export function TickedBar({
  form,
  name,
  one,
  many,
  children,
}: {
  form: string;
  name: string;
  one: string;
  many: string;
  children: ReactNode;
}) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    const selector = `input[form="${CSS.escape(form)}"][name="${CSS.escape(name)}"]:checked`;
    const read = () => setCount(document.querySelectorAll(selector).length);
    read();
    document.addEventListener("change", read);
    return () => document.removeEventListener("change", read);
  }, [form, name]);
  return (
    <div className="mos-ticked-bar" data-ticked={count ? "" : undefined}>
      <p className="mos-ticked-count" aria-live="polite">
        {count ? tickedLine(count, one, many) : ""}
      </p>
      {children}
    </div>
  );
}
