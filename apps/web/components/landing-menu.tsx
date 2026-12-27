"use client";

import { Menu } from "lucide-react";
import { useEffect, useRef, useState, type MouseEvent } from "react";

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
 * disclosure, so it opens even before the page's script has loaded; a tap on a link, a tap
 * outside it or Escape closes it.
 */
export function LandingMenu({ signInHref }: { signInHref: string }) {
  const box = useRef<HTMLDetailsElement>(null);
  const [open, setOpen] = useState(false);
  const close = (event: MouseEvent<HTMLElement>) => {
    if ((event.target as HTMLElement).closest("a")) event.currentTarget.closest("details")?.removeAttribute("open");
  };
  useEffect(() => {
    const el = box.current;
    if (!open || !el) return;
    const onDown = (e: PointerEvent) => {
      if (e.target instanceof Node && !el.contains(e.target)) el.open = false;
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      el.open = false;
      // Back to the menu button when focus was in the menu, without moving the page.
      if (document.activeElement && el.contains(document.activeElement)) el.querySelector("summary")?.focus({ preventScroll: true });
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <details ref={box} className="relative xl:hidden" onToggle={(e) => setOpen(e.currentTarget.open)}>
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
