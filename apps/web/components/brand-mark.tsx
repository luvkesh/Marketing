import { SITE_NAME } from "@/lib/site";

/** The product's mark (the landing page's logo): a rounded square with a rising line. */
export function BrandMark({ id, size = 28, withName = true }: { id: string; size?: number; withName?: boolean }) {
  return (
    <span className="flex items-center gap-2.5 font-semibold tracking-tight">
      <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden="true">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#4285f4" />
            <stop offset="0.5" stopColor="#9b72cb" />
            <stop offset="1" stopColor="#d96570" />
          </linearGradient>
        </defs>
        <rect width="32" height="32" rx="9" fill={`url(#${id})`} />
        <path
          d="M7 22 L13 16 L17 19 L25 11 M19 11 H25 V17"
          stroke="#ffffff"
          strokeWidth="2.4"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      {withName ? <span className="whitespace-nowrap">{SITE_NAME}</span> : null}
    </span>
  );
}

/**
 * The frame of the screens before a business is open (welcome, sign-in): a slim frosted bar
 * with the mark, and the content centred on the app's soft wallpaper, like iCloud's sign-in.
 */
export function WelcomeFrame({ aside, children }: { aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="mos-bar sticky top-0 z-10 border-b border-border/60">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-4 px-5">
          <BrandMark id="welcome-mark" />
          {aside}
        </div>
      </header>
      <main className="flex flex-1 flex-col items-center justify-center px-4 py-12 sm:py-16">{children}</main>
    </div>
  );
}
