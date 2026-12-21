import { Ban, CalendarClock, CircleCheck, Hammer, Lightbulb, type LucideIcon } from "lucide-react";

import type { EntryStatus } from "@/lib/calendar";

/** A picture for every calendar status: on the filters, the entries and the board's columns. */
export const STATUS_ICON: Record<EntryStatus, LucideIcon> = {
  idea: Lightbulb,
  planned: CalendarClock,
  in_production: Hammer,
  ready: CircleCheck,
  cancelled: Ban,
};
