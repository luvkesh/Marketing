"use client";

import { cn } from "@mos/ui";
import { useState } from "react";

import { markHue } from "@/lib/business-mark";
import { initial } from "@/lib/names";

/**
 * A business's mark (packages/ui css/app.css `mos-business-mark`): its logo when `logo` is
 * given and loads, otherwise its first letter (a whole emoji or accented letter, lib/names.ts
 * `initial`) on a colour that comes from its id. Used wherever a business has a tile (the
 * business list, the account menu, the sidebar), so one business looks the same everywhere.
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
  /** sm: the account menu's size; md: the business list and sidebar; lg: a choice tile's picture. */
  size?: "sm" | "md" | "lg";
}) {
  const [failed, setFailed] = useState(false);
  if (logo && !failed) {
    return (
      <span aria-hidden="true" className={cn("mos-business-mark mos-business-mark-logo", SIZE[size])}>
        {/* eslint-disable-next-line @next/next/no-img-element -- a short-lived link to the business's own logo */}
        <img src={logo} alt="" loading="lazy" onError={() => setFailed(true)} />
      </span>
    );
  }
  return (
    <span aria-hidden="true" className={cn("mos-business-mark", SIZE[size])} data-hue={markHue(id)}>
      {initial(name)}
    </span>
  );
}

const SIZE = { sm: undefined, md: "mos-business-mark-md", lg: "mos-business-mark-lg" } as const;
