"use client";

import { buttonVariants } from "@mos/ui";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

/** "1 contact ticked", "12 contacts ticked". */
export function tickedLine(count: number, one: string, many: string): string {
  return `${count.toLocaleString("en-IN")} ${count === 1 ? one : many} ticked`;
}

/**
 * The actions for the rows ticked in a long list (library: mos-ticked-bar). The actions sit at
 * the end of the list. Once a row is ticked and they are out of view, a small bar floats at the
 * bottom of the screen with the count and a button that goes to them, so a phone does not
 * scroll past every row to reach them, and the floating part stays one line high (a whole form
 * floating covered half a phone). The rows' boxes join the form by its id (`form` attribute),
 * named `name`.
 */
export function TickedBar({
  form,
  name,
  one,
  many,
  go,
  children,
}: {
  form: string;
  name: string;
  one: string;
  many: string;
  /** The floating button's words, such as "Tag them". */
  go: string;
  children: ReactNode;
}) {
  const [count, setCount] = useState(0);
  const [inView, setInView] = useState(false);
  const bar = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const selector = `input[form="${CSS.escape(form)}"][name="${CSS.escape(name)}"]:checked`;
    const read = () => setCount(document.querySelectorAll(selector).length);
    read();
    document.addEventListener("change", read);
    return () => document.removeEventListener("change", read);
  }, [form, name]);
  useEffect(() => {
    const el = bar.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const seen = new IntersectionObserver(([entry]) =>
      setInView(Boolean(entry?.isIntersecting)),
    );
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  const line = count ? tickedLine(count, one, many) : "";
  return (
    <>
      <div ref={bar} id={`${form}-actions`} className="mos-ticked-bar">
        <p className="mos-ticked-count" aria-live="polite">
          {line}
        </p>
        {children}
      </div>
      {/* On the page's body: a card that fades in (transform) would hold a fixed bar in place. */}
      {count && !inView
        ? createPortal(
            <div className="mos-ticked-float">
              <span className="mos-ticked-count">{line}</span>
              <a
                href={`#${form}-actions`}
                className={buttonVariants({ size: "sm" })}
              >
                {go}
              </a>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
