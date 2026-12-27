"use client";

import { useSyncExternalStore } from "react";

import { dateTimeIn } from "@/lib/when";

const noChange = () => () => undefined;
const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
const serverZone = () => "UTC";

/**
 * A moment on the reader's own clock, with the zone named ("19 Dec 2026, 10:11 pm (Dubai
 * time)"), for a page whose reader has no business zone yet, such as an invitation. The
 * server, which does not know the reader's zone, renders it in UTC and says so.
 */
export function LocalMoment({ iso }: { iso: string }) {
  const zone = useSyncExternalStore(noChange, browserZone, serverZone);
  return <time dateTime={iso}>{dateTimeIn(iso, zone)}</time>;
}
