"use client";

import { useEffect, useRef, useState } from "react";

import { videoPriceLine } from "@/lib/assets";

/**
 * The price of the short video as chosen: it follows the form's Length and Size fields
 * (`seconds`, `resolution`), so the words never state a length or size the person did not pick.
 */
export function VideoPrice({
  perSecond,
  currency,
  seconds,
  resolution,
}: {
  perSecond: Record<string, number>;
  currency: string | null;
  seconds: number;
  resolution: string;
}) {
  const ref = useRef<HTMLParagraphElement>(null);
  const [chosen, setChosen] = useState({ seconds, resolution });
  useEffect(() => {
    const form = ref.current?.closest("form");
    if (!form) return;
    const read = () => {
      const data = new FormData(form);
      setChosen({
        seconds: Number.parseInt(String(data.get("seconds") ?? seconds), 10) || seconds,
        resolution: String(data.get("resolution") ?? resolution),
      });
    };
    form.addEventListener("change", read);
    return () => form.removeEventListener("change", read);
  }, [seconds, resolution]);
  const line = videoPriceLine(perSecond, currency, chosen.seconds, chosen.resolution);
  return (
    <p ref={ref} className="text-[0.8125rem] text-fg-muted" data-testid="video-price" aria-live="polite">
      {line ?? "It is charged per second only once it is made."}
    </p>
  );
}
