"use client";

import {
  Badge,
  Button,
  cn,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  MotionProvider,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
  type Tone,
} from "@mos/ui";
import {
  Building2,
  Check,
  ChevronsUpDown,
  CircleUserRound,
  ClipboardCheck,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Plus,
  Settings2,
  UserPlus,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";

import { AssistantDrawer } from "@/components/assistant-drawer";
import { BusinessMark } from "@/components/business-mark";
import { CommandPalette } from "@/components/command-palette";
import { SidebarNav } from "@/components/sidebar-nav";
import { THEME_ICONS, useTheme, type ThemeLabels } from "@/components/theme-picker";
import { VoiceGuide } from "@/components/voice-guide";
import { pageArtUrl } from "@/lib/art";
import { tooWideForRound } from "@/lib/assets";
import { segmentOf, type NavGroup, type NavItem } from "@/lib/nav";
import type { PaletteLabels } from "@/lib/palette";
import { withAccount } from "@/lib/account-links";
import { LAST_BRAND_COOKIE, rememberBrand, samePage } from "@/lib/last-brand";
import { useCoarsePointer } from "@/lib/pointer";
import { compactSnapshot, cookieValue, type SavedNav, setCompact, subscribe, writeCookie } from "@/lib/nav-state";
import { setTheme, THEMES, type Theme } from "@/lib/preferences";
import { DEFAULT_LOCALE, pageLang, type Locale } from "@/lib/i18n";
import { count } from "@/lib/numbers";

export interface ShellBrand {
  id: string;
  name: string;
}

/** Another account signed in on this browser, with the businesses it can open. */
export interface ShellAccount {
  slot: number;
  email: string;
  signedOut: boolean;
  businesses: readonly ShellBrand[];
}

/**
 * The account menu's switcher, like Google's: every business of every account signed in
 * here, once per account that is a member (a business two accounts share is listed under
 * both, since each opens it with its own rights), leaving out the business as the account
 * this page acts as (`currentSlot`; null leaves the business out under every account).
 */

/** Brand pages whose words all come from the message catalogues (lib/i18n): they take the
 * person's language; every other page is marked as English. */

export function switchTargets(
  accounts: readonly ShellAccount[],
  currentOrg: string,
  currentSlot: number | null = null,
): { business: ShellBrand; email: string; slot: number }[] {
  const out: { business: ShellBrand; email: string; slot: number }[] = [];
  for (const account of accounts) {
    if (account.signedOut) continue;
    const seen = new Set<string>();
    for (const business of account.businesses) {
      if (seen.has(business.id)) continue;
      seen.add(business.id);
      if (business.id === currentOrg && (currentSlot === null || currentSlot === account.slot)) continue;
      out.push({ business, email: account.email, slot: account.slot });
    }
  }
  return out;
}

/** How many other businesses the account menu lists before it points to the full list on /o. */
export const SWITCH_SHOWN = 5;

/**
 * The businesses the account menu shows, and how many more there are. With 30 businesses the
 * menu ran 1,600px on a phone held sideways and Sign out was far below; the rest are on /o,
 * which has a filter.
 */
export function shownSwitchTargets<T>(targets: readonly T[], max = SWITCH_SHOWN): { shown: T[]; more: number } {
  if (targets.length <= max) return { shown: [...targets], more: 0 };
  return { shown: targets.slice(0, max), more: targets.length - max };
}

/** The account menu's words, in the person's language. */
export interface AccountLabels {
  yourAccount: string;
  /** "Role", before the person's role in this business. */
  role: string;
  switchBusiness: string;
  noBusinesses: string;
  /** "1 more business" and "{count} more businesses", under the first few in the account menu. */
  moreBusiness: string;
  moreBusinesses: string;
  signedOut: string;
  addAccount: string;
  allBusinesses: string;
  signOut: string;
  signOutOne: string;
  signOutAll: string;
}

/** The frame's own words (menu, brand switcher, approvals, voice guide), in the person's language. */
export interface FrameLabels {
  menu: string;
  openMenu: string;
  closeMenu: string;
  /** "The pages of {brand}", with the brand filled in. */
  menuPages: string;
  skip: string;
  demo: string;
  demoData: string;
  switchBrand: string;
  switchToBrand: string;
  allBrands: string;
  addBrand: string;
  approvals: string;
  /** "Approvals: {n} waiting"; the shell fills in the number. */
  approvalsWaiting: string;
  addBusiness: string;
  addAccountHint: string;
  voice: { label: string; on: string; off: string; again: string };
}

/** English words for the frame, for a caller that has none of its own. */
export const ENGLISH_FRAME: FrameLabels = {
  menu: "Menu",
  openMenu: "Open the menu",
  closeMenu: "Close the menu",
  menuPages: "The pages of {brand}",
  skip: "Skip to content",
  demo: "Demo",
  demoData: "Demo data",
  switchBrand: "switch brand",
  switchToBrand: "Switch to another brand",
  allBrands: "All brands",
  addBrand: "Add a brand",
  approvals: "Approvals",
  approvalsWaiting: "Approvals: {n} waiting",
  addBusiness: "Add another business",
  addAccountHint: "Sign in with a different email",
  voice: { label: "Voice guide", on: "Voice guide is on", off: "Voice guide is off", again: "Hear this page's guide again" },
};

/** "Waiting: 3" for the approvals button; more than the page shows reads "99+". */
export function waitingLabel(count: number | null): string | null {
  if (count === null || count === 0) return null;
  return count > 99 ? "99+" : String(count);
}

/**
 * The app's frame (docs/UI_UX_DESIGN_SYSTEM.md §3): a sidebar with the brand and its
 * pages, which narrows to icons on request and becomes a slide-in panel on small
 * screens, and a top bar with search, the assistant ("Chief Mo", floating at the bottom right), the pause status, what waits for
 * approval, the voice guide switch and the person's account menu (with the light, dark or auto
 * theme). Pause status and approvals stay visible on every page.
 */
export function AppShell({
  base,
  orgName,
  demo,
  brand,
  brands,
  items,
  groups,
  pause,
  waiting,
  email,
  roleName,
  mayAddBrand,
  accounts = [],
  accountSlot = null,
  canAddAccount = false,
  theme: initialTheme,
  savedNav,
  labels,
  locale = DEFAULT_LOCALE,
  logo = null,
  children,
}: {
  base: string;
  orgName: string;
  demo: boolean;
  brand: ShellBrand;
  brands: readonly ShellBrand[];
  items: readonly NavItem[];
  groups: readonly NavGroup[];
  pause: { tone: Tone; label: string };
  /** Approvals waiting on this brand, or null when they could not be read. */
  waiting: number | null;
  email: string;
  /** The member's role in words ("Super Admin", or the business's own role's name). */
  roleName: string;
  /** Whether they may add a brand (`brand.manage`). */
  mayAddBrand: boolean;
  /** Every account signed in on this browser (Google-style switching, at most five). */
  accounts?: readonly ShellAccount[];
  /** Which of them this page is opened with. */
  accountSlot?: number | null;
  /** Whether one more account can be added. */
  canAddAccount?: boolean;
  /** The theme the server rendered with (the person's cookie). */
  theme: Theme;
  /** The menu cookies the server rendered with, so hydration does not redraw the menu. */
  savedNav: SavedNav;
  /** Account-menu words in the person's language. */
  labels: {
    theme: ThemeLabels;
    preferences: string;
    search: string;
    ask: string;
    askRole: string;
    askClose: string;
    pauseStatus: string;
    palette: PaletteLabels;
    menu: { narrow: string; widen: string };
    account: AccountLabels;
    frame?: FrameLabels;
  };
  /**
   * The person's language: the frame's words are in it. A page's own content is marked as
   * English (lang="en-IN") unless that page is translated (lib/i18n `pageLang`).
   */
  locale?: Locale;
  /** A short-lived link to the business's logo, shown on the account button; null for none. */
  logo?: string | null;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const theme = useTheme(initialTheme);
  const frame = labels.frame ?? ENGLISH_FRAME;
  // The document's language is the frame's (the menus open outside it, at the end of the
  // page). The server sets it for a first load of a brand page (app/layout.tsx); this keeps it
  // right after moving here from an English page such as /o, and puts English back on leaving.
  useEffect(() => {
    document.documentElement.lang = locale;
    return () => {
      document.documentElement.lang = DEFAULT_LOCALE;
    };
  }, [locale]);
  // A narrowed menu names its pages only in hover tooltips, which a touch screen never shows,
  // so a tablet always gets the full menu (and no button to narrow it).
  const coarse = useCoarsePointer();
  const compact = useSyncExternalStore(subscribe, compactSnapshot, () => savedNav.compact) === "1" && !coarse;
  // The slide-in menu on small screens closes when one of its pages is chosen.
  const [menuOpen, setMenuOpen] = useState(false);
  // A tablet turned sideways shows the sidebar from 1024px: the slide-in menu then closes,
  // so two menus are never open at once.
  useEffect(() => {
    const wide = window.matchMedia("(min-width: 1024px)");
    const close = () => {
      if (wide.matches) setMenuOpen(false);
    };
    wide.addEventListener("change", close);
    return () => wide.removeEventListener("change", close);
  }, []);
  // A logo that cannot load, or a wide one that would shrink to a thin bar in the round
  // button (wider than twice its height), gives way to the plain account icon.
  const [logoFailed, setLogoFailed] = useState(false);

  const orgId = base.split("/")[2] ?? "";
  // Opening this business again returns to this brand, and a returning visit opens this
  // business (app/o/[org]/page.tsx, app/o/opening.ts): one remembered brand per business.
  useEffect(() => {
    writeCookie(LAST_BRAND_COOKIE, rememberBrand(cookieValue(document.cookie, LAST_BRAND_COOKIE), orgId, brand.id));
  }, [orgId, brand.id]);

  const org = `/o/${orgId}`;
  const several = accounts.length > 1;
  // Sign-out choices count only accounts still signed in: with every other one already
  // signed out, signing out of this one account would sign out of everything.
  const severalLive = accounts.filter((a) => !a.signedOut).length > 1;
  const switchTo = switchTargets(accounts, orgId, accountSlot);
  const switchList = shownSwitchTargets(switchTo);
  const signedOutAccounts = accounts.filter((a) => a.signedOut);
  const addAccount = `/auth/login?${new URLSearchParams({ add: "1", returnTo: pathname || org }).toString()}`;
  const others = brands.filter((b) => b.id !== brand.id);
  const waitingText = waitingLabel(waiting);
  // The page's 3D picture, shown beside its title and in its empty states (packages/ui/src/css/app.css).
  const pageArt = pageArtUrl(segmentOf(pathname, base));
  // Switching brand or business keeps the same kind of page (Competitors stays Competitors).
  const page = samePage(segmentOf(pathname, base));

  const brandBlock = (narrow: boolean) => (
    <div className={cn("flex items-center gap-2.5", narrow && "justify-center")}>
      <BusinessMark id={orgId} name={orgName} size="md" />
      {narrow ? null : (
        <div className="min-w-0 flex-1">
          <Link href="/o" title={orgName} className="flex min-h-6 items-center truncate text-[0.75rem] text-fg-muted hover:text-fg pointer-coarse:py-1">
            {orgName}
          </Link>
          {others.length || mayAddBrand ? (
            <DropdownMenu>
              <DropdownMenuTrigger className="flex min-h-6 w-full items-center gap-1 rounded-sm text-left text-sm font-semibold hover:text-accent-strong pointer-coarse:min-h-10">
                <span className="truncate" title={brand.name}>
                  {brand.name}
                </span>
                <ChevronsUpDown aria-hidden="true" className="size-3.5 shrink-0 text-fg-muted" />
                <span className="sr-only">: {frame.switchBrand}</span>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start">
                {others.length ? <DropdownMenuLabel>{frame.switchToBrand}</DropdownMenuLabel> : null}
                {others.map((b) => (
                  <DropdownMenuItem key={b.id} asChild>
                    <Link href={`${org}/b/${b.id}/${page}`}>{b.name}</Link>
                  </DropdownMenuItem>
                ))}
                {others.length ? (
                  <DropdownMenuItem asChild>
                    <Link href={`${org}/brands`}>{frame.allBrands}</Link>
                  </DropdownMenuItem>
                ) : null}
                {mayAddBrand ? (
                  <>
                    {others.length ? <DropdownMenuSeparator /> : null}
                    <DropdownMenuItem asChild>
                      <Link href={`${org}/brands/new`}>
                        <Plus aria-hidden="true" />
                        {frame.addBrand}
                      </Link>
                    </DropdownMenuItem>
                  </>
                ) : null}
              </DropdownMenuContent>
            </DropdownMenu>
          ) : (
            <p className="truncate text-sm font-semibold" title={brand.name}>
              {brand.name}
            </p>
          )}
        </div>
      )}
    </div>
  );

  return (
    <MotionProvider>
      {/* The first stop for the keyboard: past the menu and the top bar, straight to the page. */}
      <Button asChild variant="secondary" size="sm" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-2.5 focus:z-50 focus:h-9 focus:px-4">
        <a href="#main">{frame.skip}</a>
      </Button>
      <div
        className={cn(
          "grid min-h-screen grid-cols-1 transition-[grid-template-columns] duration-250 ease-soft",
          compact ? "lg:grid-cols-[4.25rem_1fr]" : "lg:grid-cols-[16rem_1fr]",
        )}
      >
        <aside
          aria-label={frame.menu}
          className="mos-bar sticky top-0 hidden h-screen flex-col gap-5 overflow-hidden border-r border-border/60 px-3 py-4 lg:flex"
        >
          {brandBlock(compact)}
          {demo ? (
            <div className={cn(compact && "flex justify-center")}>
              <Badge tone="warning">{compact ? frame.demo : frame.demoData}</Badge>
            </div>
          ) : null}
          {/* Only the pages scroll: with a group open on a short screen (1440x900) the button
              below was pushed half off the bottom. The padding keeps focus rings unclipped. */}
          <div data-slot="menu-scroll" className="-mx-3 -my-2 min-h-0 flex-1 scroll-py-2 overflow-y-auto overscroll-contain px-3 py-2">
            <SidebarNav
              base={base}
              items={items}
              groups={groups}
              savedGroups={savedNav.groups}
              compact={compact}
              onWiden={() => setCompact(false)}
            />
          </div>
          <div className="shrink-0 pt-2 pointer-coarse:hidden">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className={cn("w-full text-fg-muted", compact ? "justify-center px-0" : "justify-start")}
              aria-label={compact ? labels.menu.widen : undefined}
              onClick={() => setCompact(!compact)}
            >
              {compact ? <PanelLeftOpen aria-hidden="true" /> : <PanelLeftClose aria-hidden="true" />}
              {compact ? null : labels.menu.narrow}
            </Button>
          </div>
        </aside>

        <div className="flex min-w-0 flex-col">
          {/* lg: the bar's inner edges follow the page column (max-w-7xl, centred), so on a very wide
              screen search and the buttons line up with the page, not the screen's edges. */}
          <header className="mos-bar sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-border/60 px-4 sm:px-6 lg:px-[max(2rem,calc((100%_-_80rem)/2))]">
            <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="max-sm:size-10 lg:hidden"
                aria-label={frame.openMenu}
                onClick={() => setMenuOpen(true)}
              >
                <Menu aria-hidden="true" />
              </Button>
              {/* The brand row (with the close button over it) stays put; only the pages below
                  it scroll, so a long list of open groups never slides under the close button. */}
              <SheetContent side="left" className="gap-0 overflow-hidden p-0 lg:hidden" closeLabel={frame.closeMenu}>
                <SheetTitle className="sr-only">{frame.menu}</SheetTitle>
                <SheetDescription className="sr-only">{frame.menuPages.replace("{brand}", brand.name)}</SheetDescription>
                <div className="flex shrink-0 flex-col gap-5 border-b border-border/60 px-3 pt-4 pb-3">
                  {/* Room on the right for the close button, which sits over this row. */}
                  <div className="pr-11">{brandBlock(false)}</div>
                  {demo ? <Badge tone="warning">{frame.demoData}</Badge> : null}
                </div>
                <div data-slot="menu-scroll" className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 pt-3 pb-4">
                  <SidebarNav
                    base={base}
                    items={items}
                    groups={groups}
                    savedGroups={savedNav.groups}
                    onNavigate={() => setMenuOpen(false)}
                  />
                </div>
              </SheetContent>
            </Sheet>
            <div className="w-full min-w-0 max-w-sm max-sm:w-auto max-sm:shrink-0">
              <CommandPalette base={base} items={items} label={labels.search} labels={labels.palette} />
            </div>
            <div className="ml-auto flex shrink-0 items-center gap-1 sm:gap-1.5">
              <VoiceGuide base={base} labels={frame.voice} />
              <Link
                href={`${base}/pauses`}
                aria-label={labels.pauseStatus}
                // A phone has room for it only when it matters: the AI is paused or limited.
                className={cn(
                  "rounded-full transition-opacity duration-150 hover:opacity-80",
                  pause.tone === "neutral" ? "hidden sm:block" : "block",
                )}
              >
                {/* A phone's bar has no room for the words: a pause sign in the badge's colour
                    there (the link's name says it in words). */}
                <span className="hidden sm:inline-flex">
                  <Badge tone={pause.tone}>{pause.label}</Badge>
                </span>
                <span className="inline-flex sm:hidden" title={pause.label}>
                  <Badge tone={pause.tone}>
                    <Pause aria-hidden="true" className="size-3.5" />
                  </Badge>
                </span>
              </Link>
              <Button asChild variant="ghost" size="sm" className="gap-1.5">
                <Link
                  href={`${base}/approvals`}
                  aria-label={waitingText ? frame.approvalsWaiting.replace("{n}", waitingText) : frame.approvals}
                >
                  <ClipboardCheck aria-hidden="true" />
                  {waitingText ? (
                    <span className="rounded-full bg-accent-fill px-1.5 text-[0.6875rem] font-semibold leading-5 text-white">
                      {waitingText}
                    </span>
                  ) : null}
                </Link>
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button type="button" variant="ghost" size="icon-sm" aria-label={labels.account.yourAccount}>
                    {logo && !logoFailed ? (
                      // eslint-disable-next-line @next/next/no-img-element -- a short-lived link to the business's own logo
                      <img
                        src={logo}
                        alt=""
                        className="mos-account-logo"
                        onError={() => setLogoFailed(true)}
                        onLoad={(e) => {
                          if (tooWideForRound(e.currentTarget.naturalWidth, e.currentTarget.naturalHeight)) setLogoFailed(true);
                        }}
                        // The logo often loads before the page's scripts run, so onLoad never
                        // fires: check it once it is on the page too (broken or too wide).
                        ref={(img) => {
                          if (!img?.complete) return;
                          if (!img.naturalWidth || tooWideForRound(img.naturalWidth, img.naturalHeight)) setLogoFailed(true);
                        }}
                      />
                    ) : (
                      <CircleUserRound aria-hidden="true" />
                    )}
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-72">
                  <DropdownMenuLabel>
                    <span className="block truncate text-fg" title={email}>
                      {email}
                    </span>
                    <span className="block">
                      {labels.account.role}: {roleName}
                    </span>
                  </DropdownMenuLabel>
                  <DropdownMenuSeparator />
                  <DropdownMenuLabel>{labels.theme.label}</DropdownMenuLabel>
                  {THEMES.map((option) => {
                    const Icon = THEME_ICONS[option];
                    return (
                      <DropdownMenuItem
                        key={option}
                        role="menuitemradio"
                        aria-checked={option === theme}
                        onSelect={(event) => {
                          // Stay open, so the person sees the new theme and can pick again.
                          event.preventDefault();
                          setTheme(option);
                        }}
                      >
                        <Icon aria-hidden="true" />
                        <span className="flex-1">{labels.theme[option]}</span>
                        {option === theme ? <Check aria-hidden="true" className="text-accent" /> : null}
                      </DropdownMenuItem>
                    );
                  })}
                  {/* A page, not a fourth theme: set apart from the theme choices. */}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem asChild>
                    <Link href={`${base}/preferences`}>
                      <Settings2 aria-hidden="true" />
                      {labels.preferences}
                    </Link>
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  {switchTo.length > 0 ? (
                    <>
                      <DropdownMenuLabel>{labels.account.switchBusiness}</DropdownMenuLabel>
                      {switchList.shown.map(({ business, email: owner, slot }) => {
                        const inner = (
                          <>
                            <BusinessMark id={business.id} name={business.name} logo={`/o/${business.id}/logo`} />
                            <span className="min-w-0 flex-1">
                              <span className="block truncate" title={business.name}>
                                {business.name}
                              </span>
                              {several ? (
                                <span className="block truncate text-[0.6875rem] text-fg-muted">{owner}</span>
                              ) : null}
                            </span>
                          </>
                        );
                        return (
                          <DropdownMenuItem key={`${slot}:${business.id}`} asChild>
                            {/* With several accounts the link names the account (lib/accounts.ts
                                `withAccount`), as a plain link so that no prefetch chooses it. */}
                            {several ? (
                              <a href={withAccount(`/o/${business.id}?page=${page}`, slot)} className="flex items-center gap-2.5" title={business.name}>
                                {inner}
                              </a>
                            ) : (
                              <Link href={`/o/${business.id}?page=${page}`} className="flex items-center gap-2.5" title={business.name}>
                                {inner}
                              </Link>
                            )}
                          </DropdownMenuItem>
                        );
                      })}
                      {switchList.more > 0 ? (
                        <DropdownMenuItem asChild>
                          <Link href="/o">
                            <Building2 aria-hidden="true" />
                            {switchList.more === 1
                              ? labels.account.moreBusiness
                              : labels.account.moreBusinesses.replace("{count}", count(switchList.more))}
                          </Link>
                        </DropdownMenuItem>
                      ) : null}
                    </>
                  ) : null}
                  {accounts
                    .filter((a) => !a.signedOut && a.slot !== accountSlot && a.businesses.length === 0)
                    .map((a) => (
                      <DropdownMenuItem key={a.slot} asChild>
                        <Link href="/o">
                          <span className="min-w-0 flex-1">
                            <span className="block truncate">{a.email}</span>
                            <span className="block text-[0.6875rem] text-fg-muted">{labels.account.noBusinesses}</span>
                          </span>
                        </Link>
                      </DropdownMenuItem>
                    ))}
                  {signedOutAccounts.map((a) => (
                    <DropdownMenuItem key={a.slot} asChild>
                      <Link
                        href={`/auth/login?${new URLSearchParams({ hint: a.email, returnTo: "/o" }).toString()}`}
                      >
                        <span className="min-w-0 flex-1">
                          <span className="block truncate">{a.email}</span>
                          <span className="block text-[0.6875rem] text-fg-muted">{labels.account.signedOut}</span>
                        </span>
                      </Link>
                    </DropdownMenuItem>
                  ))}
                  <DropdownMenuItem asChild>
                    <Link href={accountSlot === null ? "/o#new-business" : `/o?owner=${accountSlot}#new-business`}>
                      <Plus aria-hidden="true" />
                      {frame.addBusiness}
                    </Link>
                  </DropdownMenuItem>
                  {canAddAccount ? (
                    <DropdownMenuItem asChild>
                      <Link href={addAccount}>
                        <UserPlus aria-hidden="true" />
                        <span className="min-w-0 flex-1">
                          <span className="block">{labels.account.addAccount}</span>
                          <span className="block text-[0.6875rem] text-fg-muted">{frame.addAccountHint}</span>
                        </span>
                      </Link>
                    </DropdownMenuItem>
                  ) : null}
                  <DropdownMenuItem asChild>
                    <Link href="/o">
                      <Building2 aria-hidden="true" />
                      {labels.account.allBusinesses}
                    </Link>
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  {severalLive && accountSlot !== null ? (
                    <DropdownMenuItem asChild>
                      <button type="submit" form="sign-out-one">
                        <LogOut aria-hidden="true" />
                        {labels.account.signOutOne}
                      </button>
                    </DropdownMenuItem>
                  ) : null}
                  <DropdownMenuItem asChild>
                    <button type="submit" form="sign-out">
                      <LogOut aria-hidden="true" />
                      {severalLive ? labels.account.signOutAll : labels.account.signOut}
                    </button>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <form id="sign-out" action="/auth/logout" method="post" className="hidden" />
              {severalLive && accountSlot !== null ? (
                <form id="sign-out-one" action={`/auth/logout?account=${accountSlot}`} method="post" className="hidden" />
              ) : null}
            </div>
          </header>
          <main
            id="main"
            tabIndex={-1}
            lang={pageLang(segmentOf(pathname, base), locale)}
            className="min-w-0 flex-1 px-4 py-8 outline-none sm:px-6 lg:px-8"
            data-page-art={pageArt ? "" : undefined}
            style={pageArt ? ({ "--page-art": pageArt } as CSSProperties) : undefined}
          >
            {/* The page's own width is a container ("main"): layouts that need room for columns ask
                it, not the screen, because from 1024px the menu takes 16rem of the screen. */}
            <div key={pathname} className="@container/main mx-auto w-full max-w-7xl animate-in fade-in-0 duration-200 ease-soft">
              {children}
            </div>
          </main>
        </div>
      </div>
      {/* Outside the top bar: its frosted glass would hold a fixed button inside it. */}
      <AssistantDrawer base={base} demo={demo} label={labels.ask} role={labels.askRole} closeLabel={labels.askClose} />
    </MotionProvider>
  );
}
