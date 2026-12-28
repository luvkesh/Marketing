"use client";

import { usePathname } from "next/navigation";
import { useLayoutEffect, useRef } from "react";

import { arrive } from "@/lib/page-arrival";

/**
 * Notes when a page arrived with its scripts running (lib/page-arrival.ts). A layout effect: it
 * runs before the effects of the forms on the page, which ask for it as soon as they show.
 */
export function PageArrival() {
  const path = usePathname();
  const before = useRef<string | null>(null);
  useLayoutEffect(() => {
    arrive(path, before.current);
    before.current = path;
  }, [path]);
  return null;
}
