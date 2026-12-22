"use client";

import { cn } from "@mos/ui";
import { useState } from "react";

import { markHue } from "@/lib/business-mark";

/**
 * A business's mark (packages/ui css/app.css `mos-business-mark`): its first letter on a colour
 * that comes from its id, replaced by its logo once `logo` has loaded. The letter shows while the
 * logo loads and when it cannot, so the tile is never an empty square.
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
  // Kept per link, so a new logo starts again from the letter.
  const [loaded, setLoaded] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const tryLogo = Boolean(logo) && failed !== logo;
  const shown = tryLogo && loaded === logo;
  return (
    <span
      aria-hidden="true"
      className={cn("mos-business-mark", shown && "mos-business-mark-logo", size === "lg" && "mos-business-mark-lg")}
      data-hue={markHue(id)}
    >
      {shown ? null : name.trim().slice(0, 1).toUpperCase() || "?"}
      {tryLogo && logo ? (
        // eslint-disable-next-line @next/next/no-img-element -- a short-lived link to the business's own logo
        <img
          src={logo}
          alt=""
          hidden={!shown}
          // A logo already in the browser's cache may finish before React listens for it.
          ref={(img) => {
            if (img?.complete && img.naturalWidth > 0 && loaded !== logo) setLoaded(logo);
          }}
          onLoad={() => setLoaded(logo)}
          onError={() => setFailed(logo)}
        />
      ) : null}
    </span>
  );
}
