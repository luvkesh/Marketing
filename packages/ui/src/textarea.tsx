"use client";

import { type Ref, type TextareaHTMLAttributes, useCallback, useLayoutEffect, useRef } from "react";

import { cn } from "./cn";
import { control } from "./field-control";

/** Whether the browser grows a textarea with its text by itself (CSS `field-sizing: content`). */
function sizesItself(): boolean {
  return typeof CSS !== "undefined" && typeof CSS.supports === "function" && CSS.supports("field-sizing", "content");
}

/** Sets a textarea's height to fit its text; its CSS `max-height` still caps it (then it scrolls). */
export function fitToText(el: HTMLTextAreaElement): void {
  el.style.height = "auto";
  // scrollHeight leaves out the border; offsetHeight minus clientHeight is the border's height.
  el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
}

/**
 * A text box that grows with what is typed, up to a cap, so the first line never scrolls out
 * of sight while writing on a phone. `field-sizing: content` does it where supported; elsewhere
 * a small fallback sets the height as the text changes.
 */
export function Textarea({
  className,
  onInput,
  ref,
  ...props
}: TextareaHTMLAttributes<HTMLTextAreaElement> & { ref?: Ref<HTMLTextAreaElement> }) {
  const own = useRef<HTMLTextAreaElement | null>(null);
  const setRef = useCallback(
    (el: HTMLTextAreaElement | null) => {
      own.current = el;
      if (typeof ref === "function") ref(el);
      else if (ref) ref.current = el;
    },
    [ref],
  );
  // Once shown, and whenever the value is set from outside (a controlled box, "Refine").
  useLayoutEffect(() => {
    if (own.current && !sizesItself()) fitToText(own.current);
  }, [props.value]);
  return (
    <textarea
      ref={setRef}
      className={cn(control, "min-h-24 max-h-[min(24rem,60dvh)] py-2 [field-sizing:content]", className)}
      onInput={(event) => {
        if (!sizesItself()) fitToText(event.currentTarget);
        onInput?.(event);
      }}
      {...props}
    />
  );
}
