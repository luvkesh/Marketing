import { Badge, buttonVariants, InlineAlert } from "@mos/ui";
import { ChevronRight, UserPlus } from "lucide-react";
import type { Metadata } from "next";
import { cookies } from "next/headers";
import Link from "next/link";
import { redirect } from "next/navigation";

import { Art } from "@/components/art";
import { WelcomeFrame } from "@/components/brand-mark";
import { BusinessMark } from "@/components/business-mark";
import { directoryView, MAX_ACCOUNTS, signInAgainPath, withAccount } from "@/lib/accounts";
import { accountDirectory, requireSession, type AccountBusiness } from "@/lib/auth";
import { LAST_BRAND_COOKIE } from "@/lib/last-brand";
import { SITE_NAME } from "@/lib/site";
import { roleLabel } from "@/lib/team";

import { CreateOrganizationForm } from "./create-org-form";
import { openingBusiness, ownerSlot } from "./opening";

export const metadata: Metadata = { title: "Your businesses" };

export default async function Organizations({
  searchParams,
}: {
  searchParams: Promise<{ notice?: string; open?: string; owner?: string }>;
}) {
  const { notice, open, owner } = await searchParams;
  const directory = await accountDirectory();
  const live = directory.filter((a) => !a.signedOut);
  // Nobody signed in (or every account's sign-in ended): sign in and come back.
  if (live.length === 0) await requireSession(open === "1" ? "/o?open=1" : "/o");
  // A returning visit (the landing page, a sign-in from it): straight back into the business
  // used last, or the only one. The list stays one click away in the account menu.
  if (open === "1" && !notice) {
    const target = openingBusiness(live, (await cookies()).get(LAST_BRAND_COOKIE)?.value);
    if (target) redirect(`/o/${encodeURIComponent(target)}`);
  }
  const several = directory.length > 1;
  const view = directoryView(directory);
  const first = view === "first";
  const canAdd = live.length < MAX_ACCOUNTS;
  const addHref = `/auth/login?${new URLSearchParams({ add: "1", returnTo: "/o" }).toString()}`;
  const account = (
    <form action="/auth/logout" method="post" className="flex min-w-0 items-center gap-3 text-[0.8125rem] text-fg-muted">
      <span className="hidden truncate sm:inline">
        {live.length > 1 ? `${live.length} accounts signed in` : `Signed in as ${live[0]?.email ?? ""}`}
      </span>
      <button
        className="shrink-0 rounded-full px-3 py-1.5 font-medium whitespace-nowrap text-fg transition-colors duration-150 hover:bg-fg/5"
        type="submit"
      >
        {live.length > 1 ? "Sign out of all" : "Sign out"}
      </button>
    </form>
  );
  if (view === "unreadable") {
    // Missing is not zero: never greet someone as new (and offer to make a second copy of
    // their business) because the list could not be read just now.
    return (
      <WelcomeFrame aside={account}>
        <div className="w-full max-w-md">
          <InlineAlert tone="warning" title="We could not load your businesses just now">
            <p>This is usually brief. Try again in a moment; nothing has been changed.</p>
            <Link className={buttonVariants({ variant: "secondary", size: "sm", className: "mt-3" })} href="/o" prefetch={false}>
              Try again
            </Link>
          </InlineAlert>
        </div>
      </WelcomeFrame>
    );
  }
  return (
    <WelcomeFrame aside={account}>
      <div className={`w-full ${first ? "max-w-[34rem]" : "max-w-[44rem]"}`}>
        <div className="mb-8 flex flex-col items-center gap-4 text-center">
          <Art name={first ? "sprout" : "building"} size={104} eager className="art-float" />
          <h1 className="mos-premium text-[2.5rem] leading-[1.1] text-balance sm:text-[2.875rem]">
            {first ? (
              <>
                Welcome to <em>{SITE_NAME}</em>
              </>
            ) : (
              "Your businesses"
            )}
          </h1>
          <p className="max-w-sm text-[0.9375rem] leading-relaxed text-fg-muted">
            {first
              ? <>
                  Name your business and your AI marketing team <span className="mos-hand">moves in</span>. A few
                  short setup steps come next.
                </>
              : "Open one to pick up where you left off, or add another."}
          </p>
        </div>
        {notice === "accounts_full" ? (
          <div className="mb-6">
            <InlineAlert tone="warning" title={`${MAX_ACCOUNTS} accounts are signed in already`}>
              <p>Sign out of one of them below, then add the other account.</p>
            </InlineAlert>
          </div>
        ) : null}
        {notice === "account_added" ? (
          <div className="mb-6">
            <InlineAlert tone="success" title="Account added">
              <p>It has no businesses yet. Add one below and choose it under Owned by.</p>
            </InlineAlert>
          </div>
        ) : null}
        {notice === "same_account" ? (
          <div className="mb-6">
            <InlineAlert tone="info" title="That account is already signed in here">
              <p>
                The sign-in went to an account that is already here, so nothing was added. To add another account,
                sign in with a different email. With Google, Microsoft or Apple, choose a different login on their
                screen. To add a business to this account, use Add another business below.
              </p>
            </InlineAlert>
          </div>
        ) : null}
        {notice === "suspended" ? (
          <div className="mb-6">
            <InlineAlert tone="warning" title="That organization is suspended">
              <p>
                The platform operator has suspended it, so nobody can open it and nothing it set up is published,
                sent or spent. Its data is kept. Contact support to have it resumed.
              </p>
            </InlineAlert>
          </div>
        ) : null}
        <div className={first ? "" : "grid grid-cols-[minmax(0,1fr)] items-start gap-5 md:grid-cols-2"}>
          {first ? null : (
            <section aria-labelledby="open-business" className="mos-liquid welcome-card p-3">
              <h2 id="open-business" className="px-3 pt-3 pb-2 text-[0.8125rem] font-medium text-fg-muted">
                Open a business
              </h2>
              {directory.map((entry) => (
                <div key={entry.slot} className="flex flex-col" aria-label={several ? entry.email : undefined} role={several ? "group" : undefined}>
                  {several ? (
                    <div className="flex items-center gap-2 px-3 pt-3 pb-1 text-[0.75rem] text-fg-muted">
                      <span className="min-w-0 flex-1 truncate" title={entry.email}>
                        {entry.email}
                      </span>
                      {entry.signedOut ? (
                        <Link className="font-medium text-accent-strong hover:underline" href={signInAgainPath("/o", entry)}>
                          Sign in again
                        </Link>
                      ) : null}
                      <form action={`/auth/logout?account=${entry.slot}`} method="post">
                        <button
                          type="submit"
                          className="rounded-full px-2 py-0.5 font-medium text-fg-muted hover:bg-fg/5 hover:text-fg"
                          aria-label={entry.signedOut ? `Remove ${entry.email} from this browser` : `Sign out of ${entry.email}`}
                        >
                          {entry.signedOut ? "Remove" : "Sign out"}
                        </button>
                      </form>
                    </div>
                  ) : null}
                  {entry.signedOut ? (
                    <p className="px-3 pb-2 text-[0.8125rem] text-fg-muted">Signed out. Sign in again to open its businesses.</p>
                  ) : entry.businesses === null ? (
                    <p className="px-3 pb-2 text-[0.8125rem] text-fg-muted">Its businesses could not be listed just now.</p>
                  ) : entry.businesses.length === 0 ? (
                    <p className="px-3 pb-2 text-[0.8125rem] text-fg-muted">No businesses yet.</p>
                  ) : (
                    <ul className="flex flex-col">
                      {entry.businesses.map((m) => (
                        <li key={m.id}>
                          {/* With several accounts the link names this one: a business two of
                              them share opens as the account it is listed under. */}
                          <BusinessRow business={m} slot={several ? entry.slot : null} />
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
              {canAdd ? (
                <Link
                  href={addHref}
                  className="mt-1 flex items-center gap-3 rounded-2xl px-3 py-2.5 text-[0.875rem] font-medium transition-colors duration-150 hover:bg-fg/5"
                >
                  <span aria-hidden="true" className="welcome-initial">
                    <UserPlus className="size-4" />
                  </span>
                  Add another account
                </Link>
              ) : (
                <p className="px-3 py-2.5 text-[0.75rem] text-fg-muted">
                  {MAX_ACCOUNTS} accounts is the most at once. Sign out of one to add another.
                </p>
              )}
            </section>
          )}
          <section aria-labelledby="new-business" className="mos-liquid welcome-card p-6 sm:p-8">
            <h2 id="new-business" className="mb-5 text-lg font-semibold">
              {first ? "Your business" : "Add another business"}
            </h2>
            <CreateOrganizationForm
              accounts={live.length > 1 ? live.map((a) => ({ slot: a.slot, email: a.email })) : []}
              defaultSlot={ownerSlot(live, owner, notice)}
            />
          </section>
        </div>
        <p className="mt-8 text-center text-[0.75rem] text-fg-muted">
          Your AI team never posts, sends or spends without the rules you set.
        </p>
      </div>
    </WelcomeFrame>
  );
}

function BusinessRow({ business: m, slot }: { business: AccountBusiness; slot: number | null }) {
  if (m.suspended) {
    return (
      <span className="flex items-center gap-3 rounded-2xl px-3 py-2.5 text-fg-muted">
        <span className="opacity-50">
          <BusinessMark id={m.id} name={m.name} size="lg" />
        </span>
        <span className="flex-1 truncate font-medium" title={m.name}>
          {m.name}
        </span>
        <Badge tone="warning">Suspended</Badge>
      </span>
    );
  }
  const href = slot === null ? `/o/${m.id}` : withAccount(`/o/${m.id}`, slot);
  const body = (
    <>
      <BusinessMark id={m.id} name={m.name} logo={`/o/${m.id}/logo`} size="lg" />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium" title={m.name}>
          {m.name}
        </span>
        <span className="block text-[0.75rem] text-fg-muted">{
          // GET /me leaves the name out only for an own role retired since.
          m.role === "custom" && !m.roleName ? "A retired role" : roleLabel(m.role, m.roleName)
        }</span>
      </span>
      <ChevronRight
        aria-hidden="true"
        className="size-4 text-fg-muted transition-transform duration-150 group-hover:translate-x-0.5"
      />
    </>
  );
  const className = "group flex items-center gap-3 rounded-2xl px-3 py-2.5 transition-colors duration-150 hover:bg-fg/5";
  // A link naming an account is a plain link: a prefetch must not choose the account.
  return slot === null ? (
    <Link className={className} href={href}>
      {body}
    </Link>
  ) : (
    <a className={className} href={href}>
      {body}
    </a>
  );
}
