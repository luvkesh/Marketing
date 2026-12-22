"use client";

import { Menu } from "lucide-react";
import type { MouseEvent } from "react";

const LINKS = [
  { href: "#team", label: "AI team" },
  { href: "#product", label: "How it works" },
  { href: "#result", label: "What you get" },
  { href: "#pricing", label: "Pricing" },
  { href: "#faq", label: "FAQ" },
] as const;

/**
 * The landing page's links on phones and tablets (under xl, where the header has no room for
 * them), with Sign in for phones, where the header shows only "Get started". A native
 * disclosure, so it opens even before the page's script has loaded; a tap on a link closes it.
 */
export function LandingMenu({ signInHref }: { signInHref: string }) {
  const close = (event: MouseEvent<HTMLElement>) => {
    if ((event.target as HTMLElement).closest("a")) event.currentTarget.closest("details")?.removeAttribute("open");
  };
  return (
    <details className="relative lg:hidden">
      <summary
        className="sg-theme-btn cursor-pointer list-none [&::-webkit-details-marker]:hidden"
        aria-label="Menu"
      >
        <Menu aria-hidden="true" className="size-[18px]" />
      </summary>
      <nav
        aria-label="Main"
        onClick={close}
        className="sg-frame absolute right-0 top-full z-30 mt-2 flex w-56 flex-col rounded-2xl p-2 text-sm max-sm:fixed max-sm:inset-x-4 max-sm:top-16 max-sm:w-auto"
      >
        {LINKS.map((l) => (
          <a key={l.href} href={l.href} className="sg-link rounded-xl px-3 py-2.5">
            {l.label}
          </a>
        ))}
        <a href={signInHref} className="sg-link rounded-xl px-3 py-2.5 sm:hidden">
          Sign in
        </a>
      </nav>
    </details>
  );
}
