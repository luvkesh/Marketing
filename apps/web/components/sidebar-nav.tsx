"use client";

import { Badge, cn, Tooltip, TooltipContent, TooltipTrigger } from "@mos/ui";
import { ChevronRight } from "lucide-react";
import { LayoutGroup, motion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Collapsible } from "radix-ui";
import { useEffect, useMemo, useSyncExternalStore } from "react";

import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import { NAV_ART, PAGE_ART, PAGE_BRAND } from "@/lib/art";
import { groupOf, segmentOf, type NavGroup, type NavItem } from "@/lib/nav";
import { choose, forget, groupsSnapshot, isOpen, parseChoices, subscribe } from "@/lib/nav-state";

const ITEM =
  "relative flex items-center gap-2.5 rounded-xl px-2.5 py-1.5 text-[0.875rem] transition-colors duration-150 ease-soft pointer-coarse:py-2.5";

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
  savedGroups,
  compact = false,
  onWiden,
  onNavigate,
}: {
  base: string;
  items: readonly NavItem[];
  groups: readonly NavGroup[];
  /** The groups cookie the server rendered with (lib/nav-state.ts). */
  savedGroups: string;
  compact?: boolean;
  onWiden?: () => void;
  onNavigate?: () => void;
}) {
  const pathname = usePathname();
  const current = segmentOf(pathname, base);
  const currentGroup = groupOf(current);
  const raw = useSyncExternalStore(subscribe, groupsSnapshot, () => savedGroups);
  const choices = useMemo(() => parseChoices(raw), [raw]);

  useEffect(() => {
    if (currentGroup) forget(currentGroup);
  }, [currentGroup]);

  const link = (item: NavItem) => {
    const href = `${base}/${item.segment}`;
    const active = item.segment === current;
    const art = item.icon ? NAV_ART[item.icon] : null;
    // A page inside a group shows its own picture, smaller than the group's.
    // A page about one brand's product (WhatsApp) shows that brand's official logo instead.
    const brandLogo = art ? null : (PAGE_BRAND[item.segment] ?? null);
    const pageArt = art || brandLogo ? null : (PAGE_ART[item.segment] ?? null);
    const body = (
      <Link
        href={href}
        aria-current={active ? "page" : undefined}
        aria-label={compact ? item.label : undefined}
        onClick={onNavigate}
        className={cn(
          ITEM,
          compact && "justify-center px-0",
          active ? "font-medium text-fg" : "text-fg-muted hover:bg-fg/5 hover:text-fg",
        )}
      >
        {active ? (
          // Shown in place with a short fade. It used to slide from the last page's item
          // (a shared layout), but the menu and the page scroll, so it started from the
          // wrong place and drifted for a moment, looking misaligned.
          <motion.span
            aria-hidden="true"
            className="mos-chosen-row absolute inset-0 rounded-xl"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.15 }}
          />
        ) : null}
        {art ? <Art name={art} size={28} small eager className="relative size-7 shrink-0" /> : null}
        {pageArt ? <Art name={pageArt} size={20} small className="relative size-5 shrink-0" /> : null}
        {brandLogo ? <ChannelLogo channel={brandLogo} size={20} className="relative shrink-0" /> : null}
        {compact ? null : <span className="relative line-clamp-2">{item.label}</span>}
        {compact || !item.needsPlan ? null : (
          <span className="relative ml-auto" title={`Part of the ${item.needsPlan} plan`}>
            <Badge tone="accent">{item.needsPlan}</Badge>
          </span>
        )}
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
            const art = NAV_ART[group.icon];
            const holdsCurrent = group.id === currentGroup;
            if (compact) {
              return (
                <li key={group.id}>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <button
                        type="button"
                        // Narrowed, the group's pages are not shown: the group says it holds this page.
                        aria-label={holdsCurrent ? `${group.label} (the page you are on is here)` : group.label}
                        aria-current={holdsCurrent ? "true" : undefined}
                        onClick={(event) => {
                          const keyboard = event.detail === 0;
                          choose(group.id, true);
                          onWiden?.();
                          // The narrow button goes away as the menu widens: a keyboard user goes
                          // on from the same group's wide button, not from the top of the page.
                          if (keyboard) {
                            let tries = 0;
                            const move = () => {
                              const next = document.querySelector<HTMLElement>(`[data-nav-group="${group.id}"]`);
                              if (next) next.focus();
                              else if (++tries < 20) requestAnimationFrame(move);
                            };
                            requestAnimationFrame(move);
                          }
                        }}
                        className={cn(
                          ITEM,
                          "w-full justify-center px-0",
                          holdsCurrent ? "bg-fg/[0.07] text-fg" : "text-fg-muted hover:bg-fg/5 hover:text-fg",
                        )}
                      >
                        <Art name={art} size={28} small eager className="size-7" />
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
                    data-nav-group={group.id}
                    className={cn(
                      ITEM,
                      "group w-full text-left font-medium",
                      holdsCurrent && !open ? "text-accent" : "text-fg",
                      "hover:bg-fg/5",
                    )}
                  >
                    <Art name={art} size={28} small eager className="size-7 shrink-0" />
                    <span className="line-clamp-2 flex-1">{group.label}</span>
                    <ChevronRight
                      aria-hidden="true"
                      className="size-3.5 shrink-0 text-fg-muted transition-transform duration-200 ease-soft group-data-[state=open]:rotate-90"
                    />
                  </Collapsible.Trigger>
                  {/* Room past the list for the focus ring (the clip is for the open and close
                      motion); the negative margin gives it back. */}
                  <Collapsible.Content className="-mr-1.5 -mb-1.5 flow-root overflow-clip pr-1.5 pb-1.5 data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down">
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
