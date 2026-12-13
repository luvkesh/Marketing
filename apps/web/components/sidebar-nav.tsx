"use client";

import { cn } from "@mos/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";

import type { NavItem } from "@/lib/nav";

export function SidebarNav({ base, items }: { base: string; items: NavItem[] }) {
  const pathname = usePathname();
  return (
    <nav aria-label="Modules" className="flex flex-col gap-0.5">
      {items.map((item) => {
        const href = `${base}/${item.segment}`;
        const active = pathname === href || pathname.startsWith(`${href}/`);
        return (
          <Link
            key={item.segment}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "rounded-md px-3 py-1.5 text-sm",
              active ? "bg-surface-muted font-medium text-fg" : "text-fg-muted hover:text-fg",
            )}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}
