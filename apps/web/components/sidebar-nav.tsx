"use client";

import { cn, Tooltip, TooltipContent, TooltipTrigger } from "@mos/ui";
import { ChevronRight } from "lucide-react";
import { LayoutGroup, motion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Collapsible } from "radix-ui";
import { useEffect, useMemo, useSyncExternalStore } from "react";

import { NAV_ICONS } from "@/components/nav-icons";
import { groupOf, segmentOf, type NavGroup, type NavItem } from "@/lib/nav";
import { choose, forget, groupsSnapshot, isOpen, parseChoices, serverSnapshot, subscribe } from "@/lib/nav-state";

const ITEM =
  "relative flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm transition-colors duration-150 ease-soft";

/**
 * The brand's pages: Home and Approvals at the top, the rest in groups that open on
 * demand (the one holding the current page opens by itself; other choices are kept in
 * this browser). The highlight slides to the current page. Narrowed to icons, a group's
 * icon widens the menu and opens that group.
 */
export function SidebarNav({
  base,
  items,
  groups,
  compact = false,
  onWiden,
  onNavigate,
}: {
  base: string;
  items: readonly NavItem[];
  groups: readonly NavGroup[];
  compact?: boolean;
  onWiden?: () => void;
  onNavigate?: () => void;
}) {
  const pathname = usePathname();
  const current = segmentOf(pathname, base);
  const currentGroup = groupOf(current);
  const raw = useSyncExternalStore(subscribe, groupsSnapshot, serverSnapshot);
  const choices = useMemo(() => parseChoices(raw), [raw]);

  useEffect(() => {
    if (currentGroup) forget(currentGroup);
  }, [currentGroup]);

  const link = (item: NavItem) => {
    const href = `${base}/${item.segment}`;
    const active = item.segment === current;
    const Icon = item.icon ? NAV_ICONS[item.icon] : null;
    const body = (
      <Link
        href={href}
        aria-current={active ? "page" : undefined}
        aria-label={compact ? item.label : undefined}
        onClick={onNavigate}
        className={cn(
          ITEM,
          compact && "justify-center px-0",
          active ? "font-medium text-accent-strong" : "text-fg-muted hover:bg-surface-muted hover:text-fg",
        )}
      >
        {active ? (
          <motion.span
            layoutId="nav-current"
            aria-hidden="true"
            className="absolute inset-0 rounded-md bg-accent-soft"
            transition={{ type: "spring", stiffness: 520, damping: 42 }}
          />
        ) : null}
        {Icon ? <Icon aria-hidden="true" className="relative size-4 shrink-0" /> : null}
        {compact ? null : <span className="relative truncate">{item.label}</span>}
      </Link>
    );
    if (!compact) return body;
    return (
      <Tooltip>
        <TooltipTrigger asChild>{body}</TooltipTrigger>
        <TooltipContent side="right">{item.label}</TooltipContent>
      </Tooltip>
    );
  };

  const top = items.filter((item) => !item.group);
  return (
    <nav aria-label="Modules" className="flex flex-col gap-3">
      <LayoutGroup id="sidebar">
        <ul className="flex flex-col gap-0.5">
          {top.map((item) => (
            <li key={item.segment}>{link(item)}</li>
          ))}
        </ul>
        <ul className="flex flex-col gap-0.5">
          {groups.map((group) => {
            const pages = items.filter((item) => item.group === group.id);
            if (!pages.length) return null;
            const Icon = NAV_ICONS[group.icon];
            const holdsCurrent = group.id === currentGroup;
            if (compact) {
              return (
                <li key={group.id}>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <button
                        type="button"
                        aria-label={group.label}
                        onClick={() => {
                          choose(group.id, true);
                          onWiden?.();
                        }}
                        className={cn(
                          ITEM,
                          "w-full justify-center px-0",
                          holdsCurrent ? "bg-accent-soft text-accent-strong" : "text-fg-muted hover:bg-surface-muted hover:text-fg",
                        )}
                      >
                        <Icon aria-hidden="true" className="size-4" />
                      </button>
                    </TooltipTrigger>
                    <TooltipContent side="right">{group.label}</TooltipContent>
                  </Tooltip>
                </li>
              );
            }
            const open = isOpen(choices, group.id, currentGroup);
            return (
              <li key={group.id}>
                <Collapsible.Root open={open} onOpenChange={(value) => choose(group.id, value)}>
                  <Collapsible.Trigger
                    className={cn(
                      ITEM,
                      "group w-full text-left font-medium",
                      holdsCurrent && !open ? "text-accent-strong" : "text-fg",
                      "hover:bg-surface-muted",
                    )}
                  >
                    <Icon aria-hidden="true" className="size-4 shrink-0 text-fg-muted" />
                    <span className="flex-1 truncate">{group.label}</span>
                    <ChevronRight
                      aria-hidden="true"
                      className="size-3.5 shrink-0 text-fg-muted transition-transform duration-200 ease-soft group-data-[state=open]:rotate-90"
                    />
                  </Collapsible.Trigger>
                  <Collapsible.Content className="overflow-hidden data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down">
                    <ul className="ml-[1.0625rem] flex flex-col gap-0.5 border-l border-border py-0.5 pl-2">
                      {pages.map((item) => (
                        <li key={item.segment}>{link(item)}</li>
                      ))}
                    </ul>
                  </Collapsible.Content>
                </Collapsible.Root>
              </li>
            );
          })}
        </ul>
      </LayoutGroup>
    </nav>
  );
}
