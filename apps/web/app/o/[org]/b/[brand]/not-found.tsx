import { Button } from "@mos/ui";
import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";

import { DocumentTitle } from "@/components/document-title";
import { translator } from "@/lib/i18n";
import { localizeNav } from "@/lib/i18n/nav";
import { NAV, NAV_GROUPS } from "@/lib/nav";
import { notFoundLinks } from "@/lib/not-found";
import { PATH_HEADER } from "@/lib/page-title";
import { preferences } from "@/lib/preferences-server";

export const metadata: Metadata = { title: "Page not found" };

/**
 * A record or page of this brand that is not there (a deleted record from an old email
 * link, an address typed wrong, a page the person's role does not open). Shown inside the
 * brand's frame, so the menu, search and pause status stay, with a way back.
 */
export default async function BrandNotFound() {
  const { locale } = await preferences();
  const t = translator(locale);
  const { items } = localizeNav(NAV, NAV_GROUPS, locale);
  const links = notFoundLinks((await headers()).get(PATH_HEADER) ?? "", items);
  const title = t("notfound.title");
  return (
    <>
      <DocumentTitle title={title} />
      <section className="mos-liquid mx-auto flex max-w-xl flex-col items-center rounded-[22px] px-6 py-10 text-center">
        <h1 className="text-lg font-semibold">{title}</h1>
        <p className="mt-1 text-sm text-fg-muted">{t("notfound.body")}</p>
        {links ? (
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            {links.section ? (
              <Button asChild variant="secondary">
                <Link href={links.section.href}>{t("notfound.back", { page: links.section.label })}</Link>
              </Button>
            ) : null}
            <Button asChild variant={links.section ? "ghost" : "secondary"}>
              <Link href={links.home}>{t("notfound.home")}</Link>
            </Button>
          </div>
        ) : null}
      </section>
    </>
  );
}
