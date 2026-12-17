import {
  Building2,
  ChartLine,
  House,
  Inbox,
  Megaphone,
  PenLine,
  Settings,
  ShieldCheck,
  Sparkles,
  Target,
  type LucideIcon,
} from "lucide-react";

import type { NavIcon } from "@/lib/nav";

export const NAV_ICONS: Record<NavIcon, LucideIcon> = {
  home: House,
  approvals: Inbox,
  ask: Sparkles,
  plan: Target,
  create: PenLine,
  reach: Megaphone,
  results: ChartLine,
  business: Building2,
  controls: ShieldCheck,
  settings: Settings,
};
