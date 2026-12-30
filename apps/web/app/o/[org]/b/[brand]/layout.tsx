import { InlineAlert } from "@mos/ui";
import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { AppShell } from "@/components/app-shell";
import { PlanNotice } from "@/components/plan-notice";
import { canAddAccount } from "@/lib/accounts";
import { api, data } from "@/lib/api";
import { accountDirectory, readAccounts, readSession } from "@/lib/auth";
import { deletionNotice } from "@/lib/exports";
import { roleName, translator } from "@/lib/i18n";
import { localizeNav } from "@/lib/i18n/nav";
import { NAV, NAV_GROUPS, visibleNav } from "@/lib/nav";
import { PATH_HEADER, URL_HEADER, pageTitle } from "@/lib/page-title";
import { paletteLabels } from "@/lib/palette";
import { pauseState } from "@/lib/pauses";
import { planNeeds } from "@/lib/plan-features";
import { SITE_NAME } from "@/lib/site";
import { soft } from "@/lib/soft-read";
import { navCookies, preferences } from "@/lib/preferences-server";
import { canOrgWide, rightsIn } from "@/lib/roles";
import { readWaitingBadge } from "@/lib/waiting";

/**
 * Each page's own name in the browser tab ("Calendar · AutoGrow X"), in the person's
 * language. Signed-in pages are never for search engines.
 */
export async function generateMetadata(): Promise<Metadata> {
  const { locale } = await preferences();
  const { items } = localizeNav(NAV, NAV_GROUPS, locale);
  const title = pageTitle((await headers()).get(PATH_HEADER) ?? "", items);
  // A template, so a page that names itself ("Fix a drop") keeps "· AutoGrow X" too.
  return {
    ...(title ? { title: { default: title, template: `%s · ${SITE_NAME}` } } : {}),
    robots: { index: false, follow: false },
  };
}

export default async function BrandShell({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  // The page asked for (with its query), so a sign-in that has ended brings the person back
  // to it rather than to Home: this layout's check runs before the page's own.
  const asked = (await headers()).get(URL_HEADER) ?? "";
  const here = asked === base || asked.startsWith(`${base}/`) || asked.startsWith(`${base}?`) ? asked : `${base}/home`;
  const client = await api(here);
  // Cookies only: which accounts are signed in here and which one this page acts as.
  const [signedIn, acting] = await Promise.all([readAccounts(), readSession(org)]);
  const [me, organization, brands, pauses, deletion, plan, logo, others] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } })
      .then((r) => data(r, here)),
    // The pause status in the top bar: a failure says it could not be loaded (never "AI is on").
    soft(
      client
        .GET("/api/v1/orgs/{org_id}/governance/pauses", { params: { path: { org_id: org } } })
        .then((r) => data(r, here)),
    ),
    // The deletion banner: a failure says it could not be checked, and the page still works.
    soft(
      client
        .GET("/api/v1/orgs/{org_id}/deletion", { params: { path: { org_id: org } } })
        .then((r) => ({ deletion: data(r, here) })),
    ),
    // Only for the "needs a higher plan" badges: a failure shows none.
    client
      .GET("/api/v1/orgs/{org_id}/plan", { params: { path: { org_id: org } } })
      .then((r) => r.data ?? null)
      .catch(() => null),
    // The business's logo on the account button: a failure shows the plain icon.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/logo", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => r.data?.url ?? null)
      .catch(() => null),
    // The account switcher's other accounts and their businesses: asked only when there are
    // several, so a single account costs no extra call (its own businesses come from /me).
    signedIn.length > 1 ? accountDirectory().catch(() => null) : Promise.resolve(null),
  ]);
  const directory =
    others ??
    [
      {
        slot: acting?.slot ?? 0,
        email: me.email,
        signedOut: false,
        businesses: me.memberships.map((m) => ({
          id: m.organization_id,
          name: m.organization_name,
          suspended: m.organization_status === "suspended",
        })),
      },
    ];
  const current = brands.find((b) => b.id === brand);
  const membership = me.memberships.find((m) => m.organization_id === org);
  if (!current || !membership) notFound();
  // Control is always visible (UI_UX_DESIGN_SYSTEM.md): whether agents can act, on every page.
  const { theme, locale } = await preferences();
  const savedNav = await navCookies();
  const t = translator(locale);
  const state = pauseState(pauses, brand);
  const status = { tone: state.tone, label: t(state.key, { n: state.n }) };
  const needs = planNeeds(plan?.missing_features ?? []);
  const rights = rightsIn(me, org);
  // Only a count for the top bar, counted by the API as Home counts its lists (lib/waiting.ts):
  // what this person may decide, in one request. A failure shows no number rather than
  // failing the page.
  const waiting = await readWaitingBadge(client, org, brand).catch(() => null);
  const localized = localizeNav(visibleNav(rights), NAV_GROUPS, locale);
  const menu = {
    groups: localized.groups,
    items: localized.items.map((item) =>
      needs[item.segment] ? { ...item, needsPlan: needs[item.segment]?.plan } : item,
    ),
  };

  return (
    <AppShell
      base={base}
      orgName={organization.name}
      demo={organization.data_realm === "demo"}
      brand={{ id: current.id, name: current.name }}
      brands={brands.map((b) => ({ id: b.id, name: b.name }))}
      items={menu.items}
      groups={menu.groups}
      pause={status}
      waiting={waiting}
      email={me.email}
      roleName={roleName(membership.role, membership.role_name, t)}
      mayAddBrand={canOrgWide(me, org, "brand.manage")}
      accounts={directory.map((a) => ({
        slot: a.slot,
        email: a.email,
        signedOut: a.signedOut,
        businesses: (a.businesses ?? []).filter((b) => !b.suspended).map((b) => ({ id: b.id, name: b.name })),
      }))}
      accountSlot={acting?.slot ?? null}
      canAddAccount={canAddAccount(signedIn)}
      theme={theme}
      savedNav={savedNav}
      logo={logo}
      locale={locale}
      labels={{
        theme: {
          label: t("theme.label"),
          auto: t("theme.auto"),
          light: t("theme.light"),
          dark: t("theme.dark"),
        },
        preferences: t("shell.preferences"),
        search: t("shell.search"),
        ask: t("shell.ask"),
        askRole: t("shell.ask.role"),
        askClose: t("shell.ask.close"),
        pauseStatus: t("shell.pause.status", { status: status.label }),
        palette: paletteLabels(t),
        menu: { narrow: t("shell.menu.narrow"), widen: t("shell.menu.widen") },
        account: {
          yourAccount: t("shell.account"),
          role: t("shell.role"),
          switchBusiness: t("shell.switch_business"),
          noBusinesses: t("shell.no_businesses"),
          moreBusiness: t("shell.more_business"),
          // The page fills in the count.
          moreBusinesses: t("shell.more_businesses", { count: "{count}" }),
          signedOut: t("shell.signed_out"),
          addAccount: t("shell.add_account"),
          allBusinesses: t("shell.all_businesses"),
          signOut: t("shell.sign_out"),
          signOutOne: t("shell.sign_out_one"),
          signOutAll: t("shell.sign_out_all"),
        },
        frame: {
          menu: t("shell.menu"),
          openMenu: t("shell.menu.open"),
          closeMenu: t("shell.menu.close"),
          // The shell fills in the brand and the number.
          menuPages: t("shell.menu.pages", { brand: "{brand}" }),
          skip: t("shell.skip"),
          demo: t("shell.demo"),
          demoData: t("shell.demo_data"),
          switchBrand: t("shell.brand.switch"),
          switchToBrand: t("shell.brand.switch_to"),
          allBrands: t("shell.brand.all"),
          addBrand: t("shell.brand.add"),
          approvals: t("shell.approvals"),
          approvalsWaiting: t("shell.approvals.waiting", { n: "{n}" }),
          addBusiness: t("shell.add_business"),
          addAccountHint: t("shell.add_account.hint"),
          voice: {
            label: t("shell.voice"),
            on: t("shell.voice.on"),
            off: t("shell.voice.off"),
            again: t("shell.voice.again"),
          },
        },
      }}
    >
      {!deletion ? (
        <div className="mb-6" role="region" aria-label="Scheduled deletion">
          <InlineAlert tone="info" title="We couldn't check whether this organization is scheduled for deletion just now." />
        </div>
      ) : deletion.deletion ? (
        <div className="mb-6" role="region" aria-label="Scheduled deletion">
          <InlineAlert tone="warning" title={deletionNotice(deletion.deletion)}>
            {canOrgWide(me, org, "org.export") ? (
              <Link className="font-medium underline" href={`${base}/export`}>
                Review or cancel the deletion
              </Link>
            ) : (
              "If this is a mistake, ask your Super Admin to cancel it."
            )}
          </InlineAlert>
        </div>
      ) : null}
      {plan && Object.keys(needs).length > 0 ? (
        <PlanNotice
          base={base}
          plan={plan.name}
          needs={needs}
          labels={Object.fromEntries(menu.items.map((item) => [item.segment, item.label]))}
        />
      ) : null}
      {children}
    </AppShell>
  );
}
