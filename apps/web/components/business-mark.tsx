"use client";

import { cn } from "@mos/ui";
import { useState } from "react";

import { markHue } from "@/lib/business-mark";

/**
 * A business's mark (packages/ui css/app.css `mos-business-mark`): its logo when `logo` is
 * given and loads, otherwise its first letter on a colour that comes from its id.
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
  const [failed, setFailed] = useState(false);
  if (logo && !failed) {
    return (
      <span aria-hidden="true" className={cn("mos-business-mark mos-business-mark-logo", size === "lg" && "mos-business-mark-lg")}>
        {/* eslint-disable-next-line @next/next/no-img-element -- a short-lived link to the business's own logo */}
        <img src={logo} alt="" loading="lazy" onError={() => setFailed(true)} />
      </span>
    );
  }
  return (
    <span aria-hidden="true" className={cn("mos-business-mark", size === "lg" && "mos-business-mark-lg")} data-hue={markHue(id)}>
      {name.trim().slice(0, 1).toUpperCase() || "?"}
    </span>
  );
}
