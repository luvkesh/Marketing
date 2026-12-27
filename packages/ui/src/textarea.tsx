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
 * What to tell the person when a text is longer than `max`, counted as the API counts:
 * in characters (code points), not the browser's UTF-16 units, so an emoji is one
 * character, not two. Empty when the text fits.
 */
export function lengthProblem(value: string, max: number | undefined): string {
  if (max === undefined) return "";
  const count = Array.from(value).length;
  return count > max ? `Keep this to ${max} characters. It has ${count} now.` : "";
}

/**
 * A text box that grows with what is typed, up to a cap, so the first line never scrolls out
 * of sight while writing on a phone. `field-sizing: content` does it where supported; elsewhere
 * a small fallback sets the height as the text changes. Its direction follows the text
 * (dir="auto"); pass `dir` to fix it, such as from the language being written.
 *
 * `maxLength` is not handed to the browser: the browser counts UTF-16 units, so it stops
 * short of the API's limit and can cut an emoji or a family emoji in half. Instead the box
 * keeps every character and, past the limit, holds the form back with a plain message.
 */
export function Textarea({
  className,
  onInput,
  maxLength,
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
    own.current?.setCustomValidity(lengthProblem(own.current.value, maxLength));
  }, [props.value, maxLength]);
  return (
    <textarea
      ref={setRef}
      // Words people write: the direction follows the text, so right-to-left scripts read right.
      dir="auto"
      className={cn(control, "min-h-24 max-h-[min(24rem,60dvh)] py-2 [field-sizing:content]", className)}
      onInput={(event) => {
        if (!sizesItself()) fitToText(event.currentTarget);
        event.currentTarget.setCustomValidity(lengthProblem(event.currentTarget.value, maxLength));
        onInput?.(event);
      }}
      {...props}
    />
  );
}
