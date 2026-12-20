import Link from "next/link";

const TABS = [
  { segment: "", label: "Documents" },
  { segment: "/facts", label: "Facts" },
  { segment: "/search", label: "Search" },
];

export function KnowledgeTabs({ base, active }: { base: string; active: "" | "/facts" | "/search" }) {
  return (
    <nav aria-label="Knowledge" className="mos-segmented mb-6">
      {TABS.map((t) => (
        <Link
          key={t.label}
          href={`${base}${t.segment}`}
          aria-current={t.segment === active ? "page" : undefined}
        >
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
