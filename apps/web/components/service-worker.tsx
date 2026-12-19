"use client";

import { useEffect } from "react";

/** Registers the app's service worker (public/sw.js), which caches nothing. */
export function ServiceWorker() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker
      .register("/sw.js", { scope: "/", updateViaCache: "none" })
      .catch(() => {
        // Not installable here (an old browser, or http outside localhost): the app still works.
      });
  }, []);
  return null;
}
