"use client";

import { Crosshair, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { findPointed, type ScreenItem } from "@/lib/screen";

type Box = { top: number; left: number; width: number; height: number };

const PAD = 6;

/**
 * Chief Mo's pointer: a ring around the element of the page a reply points at, with a note
 * ("Here: New budget"), library parts mos-pointer-ring and mos-pointer-note. The element is
 * scrolled into view; the ring follows it while the page scrolls or resizes, and goes away
 * with the close button, Escape, or the next press anywhere. ``onMissing`` is called when the
 * element is no longer on the page.
 */
export function ScreenPointer({
  target,
  onDone,
  onMissing,
}: {
  target: ScreenItem;
  onDone: () => void;
  onMissing: () => void;
}) {
  const [box, setBox] = useState<Box | null>(null);
  const done = useRef(onDone);
  const missing = useRef(onMissing);
  useEffect(() => {
    done.current = onDone;
    missing.current = onMissing;
  });

  useEffect(() => {
    const el = findPointed(document.getElementById("main"), target);
    if (!el) {
      missing.current();
      return;
    }
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollIntoView({ block: "center", inline: "nearest", behavior: still ? "auto" : "smooth" });
    let frame = 0;
    const follow = () => {
      const r = el.getBoundingClientRect();
      setBox((was) =>
        was && was.top === r.top && was.left === r.left && was.width === r.width && was.height === r.height
          ? was
          : { top: r.top, left: r.left, width: r.width, height: r.height },
      );
      frame = requestAnimationFrame(follow);
    };
    follow();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") done.current();
    };
    // The press that opened it has finished; the next one anywhere ends it.
    const onPress = () => done.current();
    const listen = window.setTimeout(() => window.addEventListener("pointerdown", onPress, { capture: true }), 0);
    window.addEventListener("keydown", onKey);
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(listen);
      window.removeEventListener("pointerdown", onPress, { capture: true });
      window.removeEventListener("keydown", onKey);
    };
  }, [target]);

  if (!box) return null;
  const below = box.top + box.height + PAD + 48 < window.innerHeight;
  return (
    <>
      <span
        className="mos-pointer-ring"
        aria-hidden="true"
        style={{ top: box.top - PAD, left: box.left - PAD, width: box.width + PAD * 2, height: box.height + PAD * 2 }}
      />
      <span
        className="mos-pointer-note"
        role="status"
        style={{
          left: Math.max(16, Math.min(box.left, window.innerWidth - 336)),
          ...(below ? { top: box.top + box.height + PAD + 8 } : { bottom: window.innerHeight - box.top + PAD + 8 }),
        }}
      >
        <Crosshair aria-hidden="true" />
        <span>Here: {target.text}</span>
        <button type="button" aria-label="Stop pointing" onPointerDown={(e) => e.stopPropagation()} onClick={() => done.current()}>
          <X aria-hidden="true" />
        </button>
      </span>
    </>
  );
}
