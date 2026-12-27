import Link from "next/link";

import { SITE_NAME } from "@/lib/site";

/**
 * The product's logo (owner, 2026-12-20): the AUTOGROWX wordmark from their own logo, redrawn as
 * clean lines, with the G and R exactly as in their picture and a gold arrow rising through the
 * X. Colours come from the library (packages/ui/src/css/brand.css): forest green on light pages,
 * a lighter green on dark ones. Source drawings: project files autogrow-x/.
 */
export function BrandLogo({ id, className = "mos-logo" }: { id: string; className?: string }) {
  const ink = { fill: "none", stroke: "currentColor", strokeWidth: 18, strokeLinejoin: "round" } as const;
  return (
    <svg viewBox="-14 -12 1608 112" className={className} role="img" aria-label={SITE_NAME}>
      <clipPath id={`${id}-clip`}>
        <rect x="-20" y="0" width="1646" height="100" />
      </clipPath>
      <g clipPath={`url(#${id}-clip)`}>
        <path d="M-6.3 110 L59 8 L124.3 110" {...ink} />
        <path d="M9 0 V61 A30 30 0 0 0 39 91 H73 A30 30 0 0 0 103 61 V0" transform="translate(152 0)" {...ink} />
        <path d="M0 9 H112 M56 9 V100" transform="translate(298 0)" {...ink} />
        <path d="M39 9 H111 A30 30 0 0 1 141 39 V61 A30 30 0 0 1 111 91 H39 A30 30 0 0 1 9 61 V39 A30 30 0 0 1 39 9 Z" transform="translate(444 0)" {...ink} />
        <path
          transform="translate(628 0)"
          fill="currentColor"
          d="M168 0 L46 0 A46 46 0 0 0 0 46 L0 54 A46 46 0 0 0 46 100 L132 100 A36 36 0 0 0 168 64 L168 42 L84 42 L77.28 60 L150 60 L150 64 A18 18 0 0 1 132 82 L46 82 A28 28 0 0 1 18 54 L18 46 A28 28 0 0 1 46 18 L162 18 Z"
        />
        <path
          transform="translate(830 0)"
          fill="currentColor"
          fillRule="evenodd"
          d="M0 0 H132 A28 28 0 0 1 160 28 A28 28 0 0 1 132 56 H101 L168 100 H141 L74 56 H18 V100 H0 Z M18 18 H132 A10 10 0 0 1 142 28 A10 10 0 0 1 132 38 H18 Z"
        />
        <path d="M39 9 H111 A30 30 0 0 1 141 39 V61 A30 30 0 0 1 111 91 H39 A30 30 0 0 1 9 61 V39 A30 30 0 0 1 39 9 Z" transform="translate(1032 0)" {...ink} />
        <path d="M-4.9 -10 L44 89 L88 8 L132 89 L180.9 -10" transform="translate(1216 0)" {...ink} />
        <g transform="translate(1426 0)">
          <path d="M-12 -11.3 L58 38 M92 62 L162 111.3" stroke="currentColor" strokeWidth="21" />
          <path d="M-13 110 L142 6" stroke="currentColor" strokeWidth="18" className="mos-logo-arrow" />
        </g>
      </g>
      <path d="M1542 4 L1592 -10 L1574 38 Z" fill="currentColor" className="mos-logo-arrow" />
    </svg>
  );
}

/**
 * The app icon: the logo's X with its gold arrow on a forest green square. app/icon.svg and the
 * PNG icons in public/ are this drawing (scripts in project files autogrow-x/). Its colours are
 * library tokens (--mos-glyph-*, packages/ui/src/css/brand.css).
 */
export function BrandGlyph({ id, size = 28 }: { id: string; size?: number }) {
  return (
    // No dashes: a parent that draws its lines dashed (the landing header) must not stripe the X.
    <svg viewBox="0 0 64 64" width={size} height={size} aria-hidden="true" strokeDasharray="none">
      <clipPath id={`${id}-clip`}>
        <rect x="-20" y="0" width="220" height="100" />
      </clipPath>
      <rect width="64" height="64" rx="15" fill="currentColor" className="mos-glyph-tile" />
      <g transform="translate(12.5 20.3) scale(0.26)">
        <g clipPath={`url(#${id}-clip)`}>
          <path d="M-12 -11.3 L58 38 M92 62 L162 111.3" stroke="currentColor" strokeWidth="21" className="mos-glyph-x" />
          <path d="M-13 110 L142 6" stroke="currentColor" strokeWidth="18" className="mos-glyph-arrow" />
        </g>
        <path d="M116 4 L166 -10 L148 38 Z" fill="currentColor" className="mos-glyph-arrow" />
      </g>
    </svg>
  );
}

/** The logo where a page shows the product's name: the wordmark, or the icon alone. */
export function BrandMark({ id, size = 28, withName = true }: { id: string; size?: number; withName?: boolean }) {
  return withName ? <BrandLogo id={id} /> : <BrandGlyph id={id} size={size} />;
}

/**
 * The frame of the screens before a business is open (welcome, sign-in): a slim frosted bar
 * with the mark, and the content centred on the app's soft wallpaper, like iCloud's sign-in.
 */
export function WelcomeFrame({ aside, children }: { aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="mos-bar sticky top-0 z-10 border-b border-border/60">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 sm:gap-4 sm:px-5">
          {/* Back to the home page: these screens are otherwise a dead end without Back. */}
          {/* The wordmark shrinks to the room left beside the bar's buttons, so a 320px phone
              does not pan sideways (r5-02). */}
          <div className="flex min-w-0 flex-1">
            <Link href="/" aria-label={`${SITE_NAME} home`} className="min-w-0 rounded-md">
              <BrandLogo id="welcome-mark" className="mos-logo max-w-full" />
            </Link>
          </div>
          {aside}
        </div>
      </header>
      <main className="flex flex-1 flex-col items-center justify-center px-4 py-12 sm:py-16">{children}</main>
    </div>
  );
}
