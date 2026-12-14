import { cn } from "@mos/ui";
import Link from "next/link";

const TABS = [
  { segment: "", label: "Documents" },
  { segment: "/facts", label: "Facts" },
  { segment: "/search", label: "Search" },
];

export function KnowledgeTabs({ base, active }: { base: string; active: "" | "/facts" | "/search" }) {
  return (
    <nav aria-label="Knowledge" className="mb-6 flex gap-1 border-b border-border">
      {TABS.map((t) => (
        <Link
          key={t.label}
          href={`${base}${t.segment}`}
          aria-current={t.segment === active ? "page" : undefined}
          className={cn(
            "-mb-px border-b-2 px-3 py-2 text-sm",
            t.segment === active ? "border-accent font-medium" : "border-transparent text-fg-muted hover:text-fg",
          )}
        >
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
