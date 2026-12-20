"use client";

import { useEffect, useRef } from "react";

import { pageOpened } from "./actions";

/** Tells the app the page was opened in a real browser, once per visit. Renders nothing. */
export function CountOpen({ token }: { token: string }) {
  const sent = useRef(false);
  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    void pageOpened(token);
  }, [token]);
  return null;
}
