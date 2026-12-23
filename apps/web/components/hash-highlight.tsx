"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

import { markHashed } from "@/lib/hash-highlight";

/** Highlights the item the address's #fragment names, after client navigation too (W2-14). */
export function HashHighlight() {
  return (
    <Suspense fallback={null}>
      <Mark />
    </Suspense>
  );
}

function Mark() {
  const pathname = usePathname();
  const search = useSearchParams();
  useEffect(() => {
    const mark = () => markHashed(document, window.location.hash);
    mark();
    window.addEventListener("hashchange", mark);
    return () => window.removeEventListener("hashchange", mark);
  }, [pathname, search]);
  return null;
}
