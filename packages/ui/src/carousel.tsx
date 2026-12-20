"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { cn } from "./cn";

/**
 * A left/right carousel (owner, 2026-12-20: the AI team "should rather be a left / right
 * carousel"). The track is a native scroller with snap points, so it swipes on a phone, scrolls
 * with a trackpad and works without JavaScript; the two glass buttons move it one card at a
 * time. Children are the slides: give each one `mos-carousel-slide` (an `<li>`).
 *
 * Styles: `mos-carousel`, `mos-carousel-track`, `mos-carousel-slide`, `mos-carousel-nav`,
 * `mos-carousel-btn` in styles.css. Where motion is allowed, the card in the middle is full size
 * and its neighbours sit slightly smaller and dimmer.
 */
export function Carousel({
  label,
  previousLabel = "Previous",
  nextLabel = "Next",
  className,
  children,
}: {
  /** What the carousel shows, read out by screen readers. */
  label: string;
  previousLabel?: string;
  nextLabel?: string;
  className?: string;
  children: ReactNode;
}) {
  const track = useRef<HTMLUListElement>(null);
  const [edge, setEdge] = useState({ start: true, end: false });

  const measure = useCallback(() => {
    const el = track.current;
    if (!el) return;
    setEdge({ start: el.scrollLeft <= 2, end: el.scrollLeft + el.clientWidth >= el.scrollWidth - 2 });
  }, []);

  useEffect(() => {
    const el = track.current;
    if (!el) return;
    measure();
    el.addEventListener("scroll", measure, { passive: true });
    window.addEventListener("resize", measure);
    return () => {
      el.removeEventListener("scroll", measure);
      window.removeEventListener("resize", measure);
    };
  }, [measure]);

  const move = (direction: 1 | -1) => {
    const el = track.current;
    const slides = el?.querySelectorAll<HTMLElement>(".mos-carousel-slide");
    if (!el || !slides?.[0]) return;
    // One step is the distance from one card to the next (its width plus the gap).
    const [first, second] = [slides[0], slides[1]];
    const step = second ? second.offsetLeft - first.offsetLeft : first.offsetWidth;
    const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollBy({ left: direction * step, behavior: smooth ? "smooth" : "auto" });
  };

  return (
    <div className={cn("mos-carousel", className)} role="region" aria-roledescription="carousel" aria-label={label}>
      <ul ref={track} className="mos-carousel-track" tabIndex={0} aria-label={label}>
        {children}
      </ul>
      <div className="mos-carousel-nav">
        <button type="button" className="mos-carousel-btn" aria-label={previousLabel} disabled={edge.start} onClick={() => move(-1)}>
          <ChevronLeft aria-hidden="true" size={22} strokeWidth={2.4} />
        </button>
        <button type="button" className="mos-carousel-btn" aria-label={nextLabel} disabled={edge.end} onClick={() => move(1)}>
          <ChevronRight aria-hidden="true" size={22} strokeWidth={2.4} />
        </button>
      </div>
    </div>
  );
}
