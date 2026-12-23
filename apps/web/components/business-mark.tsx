"use client";

import { cn } from "@mos/ui";
import { useEffect, useRef, useState } from "react";

import { markHue } from "@/lib/business-mark";

/**
 * A business's mark (packages/ui css/app.css `mos-business-mark`): its logo when `logo` is
 * given and loads, otherwise its first letter on a colour that comes from its id.
 *
 * The letter shows first and the logo, kept hidden, takes its place only once it has loaded:
 * on a server-rendered page the image can finish (or fail, or answer 204 with nothing) before
 * React is listening, so waiting for `onError` left a broken-image box. After hydration a
 * ref check picks up a logo that loaded early.
 */
export function BusinessMark({
  id,
  name,
  logo,
  size = "sm",
}: {
  id: string;
  name: string;
  logo?: string | null;
  /** sm: the account menu's size; lg: a choice tile's picture (`mos-business-mark-lg`). */
  size?: "sm" | "lg";
}) {
  const [loaded, setLoaded] = useState(false);
  const image = useRef<HTMLImageElement>(null);
  useEffect(() => {
    const el = image.current;
    setLoaded(Boolean(el?.complete && el.naturalWidth > 0));
  }, [logo]);
  const shown = Boolean(logo) && loaded;
  return (
    <span
      aria-hidden="true"
      className={cn("mos-business-mark", shown && "mos-business-mark-logo", size === "lg" && "mos-business-mark-lg")}
      data-hue={shown ? undefined : markHue(id)}
    >
      {shown ? null : name.trim().slice(0, 1).toUpperCase() || "?"}
      {logo ? (
        // eslint-disable-next-line @next/next/no-img-element -- a short-lived link to the business's own logo
        <img
          ref={image}
          src={logo}
          alt=""
          hidden={!shown}
          onLoad={(e) => setLoaded(e.currentTarget.naturalWidth > 0)}
          onError={() => setLoaded(false)}
        />
      ) : null}
    </span>
  );
}
